"""Headless, thread-safe mplsoccer chart generators for ScoutLens."""

from __future__ import annotations

import io
import threading
from collections.abc import Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from mplsoccer import Bumpy, PyPizza, Radar

from app.analytics.percentiles import AnalyzedMetric
from app.schemas.api import ChartType
from app.viz import PlayerAnalyticsBundle, SeasonTrendPoint

plt.rcParams["font.family"] = "DejaVu Sans"

_RENDER_LOCK = threading.Lock()

_BG_DARK = "#0F172A"
_PANEL_DARK = "#1E293B"
_BORDER_DARK = "#334155"
_TEXT_PRIMARY = "#F8FAFC"
_TEXT_MUTED = "#94A3B8"
_ACCENT_BLUE = "#38BDF8"
_ACCENT_AMBER = "#F59E0B"
_ACCENT_GREEN = "#10B981"
_ACCENT_RED = "#EF4444"

_CATEGORY_COLORS: dict[str, str] = {
    "Attacking": "#2563EB",
    "Creation": "#F59E0B",
    "Passing": "#0EA5E9",
    "Progression": "#10B981",
    "Defending": "#EF4444",
    "Discipline": "#8B5CF6",
    "Goalkeeping": "#14B8A6",
    "Overall": "#EC4899",
}

_TREND_PALETTE: tuple[str, ...] = (
    "#38BDF8",
    "#F59E0B",
    "#10B981",
    "#F472B6",
    "#A78BFA",
)


def _save_and_close(fig: Figure) -> bytes:
    """Serialize a Matplotlib Figure to PNG bytes and close it safely."""
    buf = io.BytesIO()
    try:
        fig.savefig(
            buf,
            format="png",
            dpi=150,
            bbox_inches="tight",
            facecolor=fig.get_facecolor(),
        )
        buf.seek(0)
        return buf.getvalue()
    finally:
        plt.close(fig)


def _format_subtitle(bundle: PlayerAnalyticsBundle) -> str:
    rec = bundle.analytics.record
    rel = bundle.reliability
    mins_label = f"{rec.minutes} min" if rec.minutes is not None else "0 min (unreported)"
    tier_label = rel.sample_tier.replace("_", " ")
    return (
        f"{rec.team_name}  |  {rec.league_name} {rec.season}/{str(rec.season + 1)[-2:]}"
        f"  |  {rec.position_group}  |  {mins_label} ({tier_label})"
    )


def _format_footer(bundle: PlayerAnalyticsBundle) -> str:
    rel = bundle.reliability
    cache_text = "cached" if rel.is_cached else "fresh"
    return (
        f"Source: {rel.source} ({cache_text})  |  "
        f"Peer cohort: La Liga {bundle.analytics.record.position_group}s "
        f"(n={rel.peer_group_size})  |  ScoutLens v0.1"
    )


def _render_fallback_card(
    bundle: PlayerAnalyticsBundle,
    *,
    chart_title: str,
    reason: str,
) -> bytes:
    """Render an informational PNG card when a player has 0 minutes or sparse stats."""
    rec = bundle.analytics.record
    fig, ax = plt.subplots(figsize=(8.5, 4.8), facecolor=_BG_DARK)
    try:
        ax.set_facecolor(_BG_DARK)
        ax.axis("off")

        card = mpatches.FancyBboxPatch(
            (0.04, 0.12),
            0.92,
            0.76,
            boxstyle="round,pad=0.02,rounding_size=0.03",
            facecolor=_PANEL_DARK,
            edgecolor=_ACCENT_AMBER,
            linewidth=2.0,
            transform=ax.transAxes,
        )
        ax.add_patch(card)

        ax.text(
            0.5,
            0.78,
            f"{rec.player_name} — {chart_title}",
            ha="center",
            va="center",
            fontsize=15,
            fontweight="bold",
            color=_TEXT_PRIMARY,
            transform=ax.transAxes,
        )
        ax.text(
            0.5,
            0.66,
            _format_subtitle(bundle),
            ha="center",
            va="center",
            fontsize=10,
            color=_TEXT_MUTED,
            transform=ax.transAxes,
        )
        ax.text(
            0.5,
            0.46,
            "Chart Data Unavailable",
            ha="center",
            va="center",
            fontsize=13,
            fontweight="bold",
            color=_ACCENT_AMBER,
            transform=ax.transAxes,
        )
        ax.text(
            0.5,
            0.33,
            reason,
            ha="center",
            va="center",
            fontsize=10.5,
            color=_TEXT_PRIMARY,
            wrap=True,
            transform=ax.transAxes,
        )
        ax.text(
            0.5,
            0.05,
            _format_footer(bundle),
            ha="center",
            va="center",
            fontsize=8.5,
            color=_TEXT_MUTED,
            transform=ax.transAxes,
        )
        return _save_and_close(fig)
    except Exception:
        plt.close(fig)
        raise


def _render_pizza(bundle: PlayerAnalyticsBundle) -> bytes:
    """Render a single-player percentile wheel using mplsoccer.PyPizza."""
    selected = [
        m
        for m in bundle.analytics.metrics
        if m.in_wheel and m.breakdown.percentile is not None
    ]
    if len(selected) < 3:
        return _render_fallback_card(
            bundle,
            chart_title="Percentile Pizza Wheel",
            reason="Fewer than 3 non-missing wheel metrics are available for this player.",
        )

    params = [m.short_label for m in selected]
    values = [int(round(float(m.breakdown.percentile))) for m in selected]  # type: ignore[arg-type]
    slice_colors = [
        _CATEGORY_COLORS.get(m.breakdown.category, _ACCENT_BLUE) for m in selected
    ]
    value_colors = [_TEXT_PRIMARY for _ in selected]
    value_bck_colors = list(slice_colors)

    baker = PyPizza(
        params=params,
        min_range=[0] * len(selected),
        max_range=[100] * len(selected),
        background_color=_BG_DARK,
        straight_line_color=_BORDER_DARK,
        straight_line_lw=1.0,
        last_circle_color="#94A3B8",
        last_circle_lw=1.5,
        other_circle_color=_BORDER_DARK,
        other_circle_lw=1.0,
        other_circle_ls="-.",
        inner_circle_size=18.0,
    )

    fig: Figure | None = None
    try:
        fig, _ = baker.make_pizza(
            values,
            figsize=(8.5, 9.0),
            param_location=110,
            slice_colors=slice_colors,
            value_colors=value_colors,
            value_bck_colors=value_bck_colors,
            blank_alpha=0.25,
            kwargs_slices={"edgecolor": _BG_DARK, "zorder": 2, "linewidth": 1.4},
            kwargs_params={"color": _TEXT_PRIMARY, "fontsize": 10.5},
            kwargs_values={
                "color": _TEXT_PRIMARY,
                "fontsize": 10,
                "fontweight": "bold",
                "zorder": 3,
                "bbox": {
                    "edgecolor": _BG_DARK,
                    "facecolor": _PANEL_DARK,
                    "boxstyle": "round,pad=0.22",
                    "lw": 1.0,
                },
            },
        )
        rec = bundle.analytics.record
        fig.text(
            0.5,
            0.965,
            f"{rec.player_name} — Percentile Pizza",
            ha="center",
            fontsize=16,
            fontweight="bold",
            color=_TEXT_PRIMARY,
        )
        fig.text(
            0.5,
            0.932,
            _format_subtitle(bundle),
            ha="center",
            fontsize=10,
            color=_TEXT_MUTED,
        )
        fig.text(
            0.5,
            0.025,
            _format_footer(bundle),
            ha="center",
            fontsize=8.5,
            color=_TEXT_MUTED,
        )
        return _save_and_close(fig)
    except Exception:
        if fig is not None:
            plt.close(fig)
        raise


def _render_radar(bundle: PlayerAnalyticsBundle) -> bytes:
    """Render player vs peer-group median comparison using mplsoccer.Radar."""
    selected = [
        m
        for m in bundle.analytics.metrics
        if m.in_wheel
        and m.comparable_value is not None
        and m.peer_median_comparable is not None
        and m.cohort_min is not None
        and m.cohort_max is not None
    ]
    if len(selected) < 3:
        return _render_fallback_card(
            bundle,
            chart_title="Per-90 Peer Radar",
            reason="Fewer than 3 comparable non-missing metrics are available for radar comparison.",
        )

    params: list[str] = []
    lows: list[float] = []
    highs: list[float] = []
    player_vals: list[float] = []
    peer_medians: list[float] = []
    lower_is_better: list[str] = []

    for m in selected:
        p_val = float(m.comparable_value)  # type: ignore[arg-type]
        med_val = float(m.peer_median_comparable)  # type: ignore[arg-type]
        c_min = float(m.cohort_min)  # type: ignore[arg-type]
        c_max = float(m.cohort_max)  # type: ignore[arg-type]

        low_i = min(c_min, p_val, med_val)
        high_i = max(c_max, p_val, med_val)
        # Guard Radar normalization against zero-variance cohorts (min == max).
        if high_i - low_i < 1e-6:
            high_i = low_i + 0.1

        params.append(m.short_label)
        lows.append(low_i)
        highs.append(high_i)
        player_vals.append(p_val)
        peer_medians.append(med_val)
        if m.breakdown.lower_is_better:
            lower_is_better.append(m.short_label)

    radar = Radar(
        params=params,
        min_range=lows,
        max_range=highs,
        lower_is_better=lower_is_better or None,
        round_int=[False] * len(selected),
        num_rings=4,
        ring_width=1,
        center_circle_radius=1,
    )

    fig: Figure | None = None
    try:
        fig, ax = radar.setup_axis(facecolor=_BG_DARK)
        fig.set_size_inches(8.5, 9.0)
        radar.draw_circles(
            ax=ax,
            facecolor=_PANEL_DARK,
            edgecolor=_BORDER_DARK,
            lw=1.2,
        )
        radar.draw_radar_compare(
            player_vals,
            peer_medians,
            ax=ax,
            kwargs_radar={"facecolor": _ACCENT_BLUE, "alpha": 0.55},
            kwargs_compare={"facecolor": _ACCENT_AMBER, "alpha": 0.42},
        )
        radar.draw_range_labels(ax=ax, fontsize=8.5, color="#CBD5E1")
        radar.draw_param_labels(
            ax=ax,
            fontsize=10.0,
            color=_TEXT_PRIMARY,
            wrap=14,
            offset=1.15,
        )

        rec = bundle.analytics.record
        fig.text(
            0.5,
            0.96,
            f"{rec.player_name} vs La Liga {rec.position_group} Median",
            ha="center",
            fontsize=15.5,
            fontweight="bold",
            color=_TEXT_PRIMARY,
        )
        fig.text(
            0.5,
            0.928,
            _format_subtitle(bundle),
            ha="center",
            fontsize=10,
            color=_TEXT_MUTED,
        )

        legend_handles = [
            mpatches.Patch(color=_ACCENT_BLUE, alpha=0.75, label=rec.player_name),
            mpatches.Patch(
                color=_ACCENT_AMBER,
                alpha=0.70,
                label=f"{rec.position_group} Median (n={bundle.reliability.peer_group_size})",
            ),
        ]
        ax.legend(
            handles=legend_handles,
            loc="upper center",
            bbox_to_anchor=(0.5, -0.02),
            ncol=2,
            frameon=False,
            labelcolor=_TEXT_PRIMARY,
            fontsize=10,
        )
        fig.text(
            0.5,
            0.02,
            _format_footer(bundle),
            ha="center",
            fontsize=8.5,
            color=_TEXT_MUTED,
        )
        return _save_and_close(fig)
    except Exception:
        if fig is not None:
            plt.close(fig)
        raise


def _percentile_color(pct: float) -> str:
    if pct >= 75.0:
        return _ACCENT_GREEN
    if pct >= 50.0:
        return _ACCENT_BLUE
    if pct >= 25.0:
        return _ACCENT_AMBER
    return _ACCENT_RED


def _format_bar_annotation(metric: AnalyzedMetric) -> str:
    pct = metric.breakdown.percentile
    pct_str = f"{pct:.0f}th" if pct is not None else "—"
    if metric.is_rate:
        raw = metric.breakdown.raw_value
        med = metric.peer_median_comparable
        if metric.breakdown.unit == "%":
            raw_s = f"{float(raw):.1f}%" if raw is not None else "—"
            med_s = f"{float(med):.1f}%" if med is not None else "—"
        else:
            raw_s = f"{float(raw):.2f}" if raw is not None else "—"
            med_s = f"{float(med):.2f}" if med is not None else "—"
        return f"{pct_str}  |  {raw_s} (med {med_s})"

    p90 = metric.breakdown.per_90
    med90 = metric.breakdown.peer_median_per_90
    p90_s = f"{p90:.2f}/90" if p90 is not None else "—"
    med_s = f"{med90:.2f}" if med90 is not None else "—"
    return f"{pct_str}  |  {p90_s} (med {med_s})"


def _render_bars(
    bundle: PlayerAnalyticsBundle,
    *,
    title_override: str | None = None,
    subtitle_note: str | None = None,
) -> bytes:
    """Render horizontal percentile and per-90 comparison bar chart."""
    available = [m for m in bundle.analytics.metrics if m.breakdown.percentile is not None]
    if not available:
        return _render_fallback_card(
            bundle,
            chart_title=title_override or "Metric Percentile Bars",
            reason="No non-missing percentile metrics are available to plot.",
        )

    ordered = list(reversed(available))
    labels = [
        f"{m.breakdown.label}{' (low=good)' if m.breakdown.lower_is_better else ''}"
        for m in ordered
    ]
    pcts = [float(m.breakdown.percentile) for m in ordered]  # type: ignore[arg-type]
    colors = [_percentile_color(p) for p in pcts]

    fig_height = max(5.2, 0.5 * len(ordered) + 2.2)
    fig, ax = plt.subplots(figsize=(9.6, fig_height), facecolor=_BG_DARK)
    try:
        ax.set_facecolor(_PANEL_DARK)
        y_pos = list(range(len(ordered)))
        ax.barh(y_pos, pcts, height=0.62, color=colors, edgecolor=_BG_DARK, linewidth=0.8, zorder=3)
        ax.axvline(50.0, color="#CBD5E1", linestyle="--", linewidth=1.1, alpha=0.7, zorder=2)

        for idx, (metric, pct) in enumerate(zip(ordered, pcts, strict=True)):
            ax.text(
                min(pct + 1.8, 102.0),
                idx,
                _format_bar_annotation(metric),
                va="center",
                ha="left",
                fontsize=8.8,
                color=_TEXT_PRIMARY,
                zorder=4,
            )

        ax.set_yticks(y_pos)
        ax.set_yticklabels(labels, fontsize=9.5, color=_TEXT_PRIMARY)
        ax.set_xlim(0.0, 138.0)
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.set_xticklabels(["0", "25", "50", "75", "100"], fontsize=9, color=_TEXT_MUTED)
        ax.set_xlabel("Peer-Group Percentile (0–100)", fontsize=9.5, color=_TEXT_MUTED)
        ax.grid(axis="x", color=_BORDER_DARK, linestyle=":", linewidth=0.8, alpha=0.8, zorder=1)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        for spine in ("left", "bottom"):
            ax.spines[spine].set_color(_BORDER_DARK)

        rec = bundle.analytics.record
        title = title_override or f"{rec.player_name} — Role Percentile Breakdown"
        fig.suptitle(title, y=0.98, fontsize=14.5, fontweight="bold", color=_TEXT_PRIMARY)
        subtitle = _format_subtitle(bundle)
        if subtitle_note:
            subtitle = f"{subtitle}\n{subtitle_note}"
        ax.set_title(subtitle, pad=12, fontsize=9.5, color=_TEXT_MUTED)
        fig.text(0.5, 0.01, _format_footer(bundle), ha="center", fontsize=8.3, color=_TEXT_MUTED)
        return _save_and_close(fig)
    except Exception:
        plt.close(fig)
        raise


def _render_trend(
    bundle: PlayerAnalyticsBundle,
    season_histories: Sequence[SeasonTrendPoint],
) -> bytes:
    """Render multi-season percentile trajectory using mplsoccer.Bumpy."""
    active_seasons = sorted(
        [pt for pt in season_histories if pt.minutes is not None and pt.minutes > 0],
        key=lambda pt: pt.season,
    )
    if len(active_seasons) < 2:
        rec = bundle.analytics.record
        return _render_bars(
            bundle,
            title_override=f"{rec.player_name} — Single-Season Snapshot",
            subtitle_note=(
                "Multi-season Bumpy trend unavailable (fewer than 2 active seasons); "
                "showing current season percentiles."
            ),
        )

    # Pick up to 5 role metrics with non-None percentiles across ALL active seasons.
    by_season_maps: list[dict[str, AnalyzedMetric]] = [
        {m.breakdown.key: m for m in pt.analytics.metrics} for pt in active_seasons
    ]
    candidate_metrics = [
        m for m in active_seasons[-1].analytics.metrics if m.in_wheel
    ] + [m for m in active_seasons[-1].analytics.metrics if not m.in_wheel]

    common_keys: list[str] = []
    common_labels: dict[str, str] = {}
    for metric in candidate_metrics:
        key = metric.breakdown.key
        if all(
            key in smap and smap[key].breakdown.percentile is not None
            for smap in by_season_maps
        ):
            common_keys.append(key)
            common_labels[key] = metric.breakdown.label
        if len(common_keys) >= 5:
            break

    if len(common_keys) < 2:
        return _render_fallback_card(
            bundle,
            chart_title="Season Percentile Trend",
            reason="Fewer than 2 metrics have valid percentiles across multiple seasons.",
        )

    # Bumpy.plot (upside_down=False) maps 1-based top-to-bottom rank onto an even-length y_list
    # cleanly: y_list[0]="100" sits at the top tick and y_list[-1]="0" sits at the bottom tick.
    y_list = ["100", "80", "60", "40", "20", "0"]
    x_list = [
        f"{pt.season}/{str(pt.season + 1)[-2:]}\n({pt.team_name}, {pt.minutes}m)"
        for pt in active_seasons
    ]

    values: dict[str, list[float]] = {}
    highlight_dict: dict[str, str] = {}
    for idx, key in enumerate(common_keys):
        label = common_labels[key]
        rank_positions: list[float] = []
        for smap in by_season_maps:
            pct = float(smap[key].breakdown.percentile)  # type: ignore[arg-type]
            # Linear mapping: pct=100 -> 1.0 (top), pct=0 -> 6.0 (bottom)
            rank_pos = 1.0 + ((100.0 - pct) / 100.0) * (len(y_list) - 1)
            rank_positions.append(rank_pos)
        values[label] = rank_positions
        highlight_dict[label] = _TREND_PALETTE[idx % len(_TREND_PALETTE)]

    bumpy = Bumpy(
        background_color=_BG_DARK,
        scatter_color="#475569",
        line_color="#475569",
        scatter_points="o",
        scatter_primary="o",
        scatter_size=110,
        ticklabel_size=10,
        curviness=0.75,
        label_size=11,
        labelpad=14,
        label_color=_TEXT_PRIMARY,
    )

    fig: Figure | None = None
    try:
        fig, ax = bumpy.plot(
            x_list=x_list,
            y_list=y_list,
            values=values,
            highlight_dict=highlight_dict,
            figsize=(9.5, 6.0),
            lw=2.8,
            x_label="La Liga Season",
            y_label="Peer Percentile",
            xlim=(-0.35, len(active_seasons) - 0.65),
            ylim=(0.4, len(y_list) + 0.6),
            upside_down=False,
        )
        ax.grid(axis="y", color=_BORDER_DARK, linestyle=":", linewidth=0.8, alpha=0.6)

        rec = bundle.analytics.record
        fig.suptitle(
            f"{rec.player_name} — Multi-Season Percentile Trend",
            y=0.98,
            fontsize=15,
            fontweight="bold",
            color=_TEXT_PRIMARY,
        )
        ax.set_title(
            f"La Liga {rec.position_group} Peer Percentiles Across Active Seasons",
            pad=12,
            fontsize=10,
            color=_TEXT_MUTED,
        )

        legend_handles = [
            mpatches.Patch(color=color, label=label)
            for label, color in highlight_dict.items()
        ]
        ax.legend(
            handles=legend_handles,
            loc="upper center",
            bbox_to_anchor=(0.5, -0.18),
            ncol=min(3, len(legend_handles)),
            frameon=False,
            labelcolor=_TEXT_PRIMARY,
            fontsize=9.2,
        )
        fig.text(0.5, 0.01, _format_footer(bundle), ha="center", fontsize=8.3, color=_TEXT_MUTED)
        return _save_and_close(fig)
    except Exception:
        if fig is not None:
            plt.close(fig)
        raise


def render_player_chart(
    chart_type: ChartType,
    bundle: PlayerAnalyticsBundle,
    *,
    season_histories: Sequence[SeasonTrendPoint] = (),
) -> bytes:
    """Thread-safely render one of the 4 ScoutLens mplsoccer PNG charts."""
    rec = bundle.analytics.record
    with _RENDER_LOCK:
        if rec.minutes is None or rec.minutes <= 0:
            title_map: dict[ChartType, str] = {
                "pizza": "Percentile Pizza Wheel",
                "radar": "Per-90 Peer Radar",
                "trend": "Season Percentile Trend",
                "bars": "Metric Percentile Bars",
            }
            return _render_fallback_card(
                bundle,
                chart_title=title_map[chart_type],
                reason=(
                    bundle.reliability.small_sample_warning
                    or "Player has 0 recorded minutes; per-90 and percentile charts are unavailable."
                ),
            )

        if chart_type == "pizza":
            return _render_pizza(bundle)
        if chart_type == "radar":
            return _render_radar(bundle)
        if chart_type == "trend":
            return _render_trend(bundle, season_histories)
        if chart_type == "bars":
            return _render_bars(bundle)
        raise ValueError(f"Unsupported chart_type: {chart_type!r}")
