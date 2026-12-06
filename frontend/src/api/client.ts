import type {
  CompetitionInfo,
  HealthResponse,
  HiddenGemDetailResponse,
  PlayerClusterResponse,
  PlayerProfileResponse,
  PlayerSearchResponse,
  PositionFilter,
  ScalerKind,
  SeasonsResponse,
  SimilarPlayersResponse,
} from "../types/scoutlens";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

interface FastApiValidationErrorItem {
  type?: string;
  loc?: Array<string | number>;
  msg?: string;
}

interface FastApiErrorPayload {
  detail?: string | FastApiValidationErrorItem[];
}

export class ApiClientError extends Error {
  public readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
  }
}

export function buildApiUrl(path: string): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE_URL}${normalizedPath}`;
}

export function resolveChartUrl(chartPath: string): string {
  if (/^https?:\/\//i.test(chartPath)) {
    return chartPath;
  }
  return buildApiUrl(chartPath);
}

async function parseErrorMessage(response: Response): Promise<string> {
  const fallback = `Request failed (${response.status} ${response.statusText || "Error"})`;
  try {
    const contentType = response.headers.get("content-type") ?? "";
    if (!contentType.includes("application/json")) {
      const text = (await response.text()).trim();
      return text || fallback;
    }
    const payload = (await response.json()) as FastApiErrorPayload;
    if (typeof payload.detail === "string" && payload.detail.trim().length > 0) {
      return payload.detail;
    }
    if (Array.isArray(payload.detail) && payload.detail.length > 0) {
      const messages = payload.detail
        .map((item) => {
          const location = Array.isArray(item.loc) ? item.loc.join(".") : "";
          const msg = item.msg ?? "Invalid request parameter";
          return location ? `${location}: ${msg}` : msg;
        })
        .filter((entry) => entry.length > 0);
      if (messages.length > 0) {
        return messages.join("; ");
      }
    }
  } catch {
    return fallback;
  }
  return fallback;
}

async function fetchJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(buildApiUrl(path), {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });

  if (!response.ok) {
    const message = await parseErrorMessage(response);
    throw new ApiClientError(message, response.status);
  }

  return (await response.json()) as T;
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return fetchJson<HealthResponse>("/api/health", signal);
}

export function getCompetitions(signal?: AbortSignal): Promise<CompetitionInfo[]> {
  return fetchJson<CompetitionInfo[]>("/api/competitions", signal);
}

export function getSeasons(leagueId = 140, signal?: AbortSignal): Promise<SeasonsResponse> {
  const params = new URLSearchParams({ league_id: String(leagueId) });
  return fetchJson<SeasonsResponse>(`/api/seasons?${params.toString()}`, signal);
}

export interface SearchPlayersParams {
  query: string;
  leagueId: number;
  season: number | null;
  position: PositionFilter;
  signal?: AbortSignal;
}

export function searchPlayers(params: SearchPlayersParams): Promise<PlayerSearchResponse> {
  const searchParams = new URLSearchParams({
    q: params.query.trim(),
    league_id: String(params.leagueId),
  });
  if (params.season !== null) {
    searchParams.set("season", String(params.season));
  }
  if (params.position !== "all") {
    searchParams.set("position", params.position);
  }
  return fetchJson<PlayerSearchResponse>(
    `/api/players/search?${searchParams.toString()}`,
    params.signal,
  );
}

export interface GetPlayerProfileParams {
  playerId: number;
  leagueId: number;
  season: number | null;
  teamId: number | null;
  signal?: AbortSignal;
}

export function getPlayerProfile(
  params: GetPlayerProfileParams,
): Promise<PlayerProfileResponse> {
  const searchParams = new URLSearchParams({
    league_id: String(params.leagueId),
  });
  if (params.season !== null) {
    searchParams.set("season", String(params.season));
  }
  if (params.teamId !== null) {
    searchParams.set("team_id", String(params.teamId));
  }
  return fetchJson<PlayerProfileResponse>(
    `/api/players/${params.playerId}?${searchParams.toString()}`,
    params.signal,
  );
}

export interface GetPlayerHiddenGemParams extends GetPlayerProfileParams {
  delta?: number;
}

export function getPlayerHiddenGem(
  params: GetPlayerHiddenGemParams,
): Promise<HiddenGemDetailResponse> {
  const searchParams = new URLSearchParams({
    league_id: String(params.leagueId),
  });
  if (params.season !== null) {
    searchParams.set("season", String(params.season));
  }
  if (params.teamId !== null) {
    searchParams.set("team_id", String(params.teamId));
  }
  if (params.delta !== undefined) {
    searchParams.set("delta", String(params.delta));
  }
  return fetchJson<HiddenGemDetailResponse>(
    `/api/players/${params.playerId}/hidden-gem?${searchParams.toString()}`,
    params.signal,
  );
}

export interface GetSimilarPlayersParams extends GetPlayerProfileParams {
  topK?: number;
  scaler?: ScalerKind;
}

export function getSimilarPlayers(
  params: GetSimilarPlayersParams,
): Promise<SimilarPlayersResponse> {
  const searchParams = new URLSearchParams({
    league_id: String(params.leagueId),
  });
  if (params.season !== null) {
    searchParams.set("season", String(params.season));
  }
  if (params.teamId !== null) {
    searchParams.set("team_id", String(params.teamId));
  }
  if (params.topK !== undefined) {
    searchParams.set("top_k", String(params.topK));
  }
  if (params.scaler !== undefined) {
    searchParams.set("scaler", params.scaler);
  }
  return fetchJson<SimilarPlayersResponse>(
    `/api/players/${params.playerId}/similar?${searchParams.toString()}`,
    params.signal,
  );
}

export interface GetPlayerClusterParams extends GetPlayerProfileParams {
  scaler?: ScalerKind;
}

export function getPlayerCluster(
  params: GetPlayerClusterParams,
): Promise<PlayerClusterResponse> {
  const searchParams = new URLSearchParams({
    league_id: String(params.leagueId),
  });
  if (params.season !== null) {
    searchParams.set("season", String(params.season));
  }
  if (params.teamId !== null) {
    searchParams.set("team_id", String(params.teamId));
  }
  if (params.scaler !== undefined) {
    searchParams.set("scaler", params.scaler);
  }
  return fetchJson<PlayerClusterResponse>(
    `/api/players/${params.playerId}/cluster?${searchParams.toString()}`,
    params.signal,
  );
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}
