import { apiFetch, apiUrl as baseApiUrl } from "@/lib/api";
import { invalidateClientCache, withClientCache } from "@/lib/client-cache";
import type { ImaKnowledgeBaseOption } from "@/lib/ima-connection";

function inKnowledgeLibrary(): boolean {
  return (
    typeof window !== "undefined" &&
    /^\/knowledge-bases(?:\/|$)/.test(window.location.pathname)
  );
}

function apiUrl(path: string): string {
  const url = baseApiUrl(path);
  return inKnowledgeLibrary() &&
    path.startsWith("/api/knowledge-bases") &&
    !path.includes("resource_library=")
    ? `${url}${url.includes("?") ? "&" : "?"}resource_library=true`
    : url;
}

const KNOWLEDGE_CACHE_PREFIX = "knowledge:";

export type EmbeddingModelSelection = { profile_id: string; model_id: string };
export type EmbeddingUsage = EmbeddingModelSelection & {
  name: string;
  workspace_name: string;
};

export interface IndexingLLMSelection {
  profile_id: string;
  model_id: string;
  reasoning_effort?: string;
}

export interface KnowledgeBaseSummary {
  id?: string;
  name: string;
  is_default?: boolean;
  status?: string;
  path?: string;
  metadata?: Record<string, unknown>;
  progress?: Record<string, unknown>;
  statistics?: Record<string, unknown>;
  source?: "admin" | "user";
  assigned?: boolean;
  read_only?: boolean;
  provenance_label?: string;
  available?: boolean;
}

export interface RagProviderSummary {
  id: string;
  name: string;
  description: string;
  /** Whether the engine is ready to use (e.g. its API key is set). */
  configured?: boolean;
  /** Actionable reason when configured is false. */
  readiness_reason?: string;
  /** Whether the engine needs an API key configured before use. */
  requires_api_key?: boolean;
  /** Retrieval modes this engine supports (empty for mode-less engines). */
  modes?: string[];
  /** The active default retrieval mode for this engine. */
  default_mode?: string;
  /** Whether an existing index for this engine can be linked in place. */
  linkable?: boolean;
  /** The engine works, but reusable defaults have not been configured yet. */
  setup_required?: boolean;
}

export interface PageIndexConfig {
  api_key_set: boolean;
  configured: boolean;
}

/** Account-level Tencent IMA credentials, shared by every `ima` KB. */
export interface ImaAccountConfig {
  client_id: string;
  api_key_set: boolean;
  configured: boolean;
}

export interface LlamaIndexConfig {
  version: number;
  /** "hybrid" (BM25 + vector fusion) or "vector" only. */
  retrieval_profile: "hybrid" | "vector";
  /** Default number of chunks a query returns. */
  top_k: number;
  vector_top_k_multiplier: number;
  bm25_top_k_multiplier: number;
  /** Optional Hugging Face cross-encoder model; empty disables reranking. */
  reranker_model: string;
  /** First-stage candidates scored by the optional cross-encoder. */
  rerank_top_k: number;
  /** Vector index type used by the next full index build. */
  vector_index_type: "flat" | "hnsw";
  hnsw_m: number;
  hnsw_ef_construction: number;
  hnsw_ef_search: number;
  /** Chunk geometry — applies to documents indexed after the change. */
  chunk_size: number;
  chunk_overlap: number;
}

export interface GraphRagConfig {
  version: number;
  response_type: string;
  community_level: number;
  dynamic_community_selection: boolean;
}

export interface LightRagRoleModel {
  mode: "inherit" | "model" | "disabled";
  selection?: IndexingLLMSelection | null;
  reasoning_effort?: string | null;
  max_async: number;
  timeout: number;
}

export interface LightRagRoleModels {
  base: IndexingLLMSelection;
  extract: LightRagRoleModel;
  keyword: LightRagRoleModel;
  query: LightRagRoleModel;
  vlm: LightRagRoleModel;
}

export interface LightRagIndexingSelection {
  extract: IndexingLLMSelection;
  vlm: { mode: "disabled" | "enabled"; selection?: IndexingLLMSelection };
}

export interface LightRagConfig {
  role_models?: LightRagRoleModels;
  version: number;
  top_k: number;
  response_type: string;
  /** Frozen documents LightRAG parses in parallel while indexing. */
  max_concurrent_files: number;
  /** Concurrent LLM calls LightRAG's internal queue issues. */
  llm_model_max_async: number;
  /** Extra extraction passes per chunk, to recover missed entities. */
  entity_extract_max_gleaning: number;
  /** Per-call timeout for LightRAG's LLM requests, in seconds. */
  llm_timeout: number;
  /** Query model and default indexing selection; empty uses the active chat model. */
  llm_profile_id: string;
  llm_model_id: string;
}

export interface LightRagServerConfig {
  server_url: string;
  api_key_set: boolean;
  configured: boolean;
}

export interface PreflightCheck {
  key: string;
  label: string;
  ok: boolean;
  detail: string;
  /** Optional checks don't gate overall readiness (e.g. BM25, vision). */
  optional: boolean;
}

export interface EnginePreflight {
  ok: boolean;
  checks: PreflightCheck[];
}

export interface ModelOption {
  profile_id: string;
  profile_name: string;
  model_id: string;
  label: string;
  model: string;
  detail: string;
}

export interface ModelKindOptions {
  active: { profile_id: string | null; model_id: string | null };
  options: ModelOption[];
}

export interface GraphRagModelCompatibility {
  status: "compatible" | "incompatible" | "unverifiable";
  compatible: boolean | null;
  code: string;
  message: string;
  model: string;
  binding: string;
  retryable: boolean;
}

/** Map of service kind ("llm" | "embedding") → its options + active selection. */
export type ModelOptionsByKind = Record<string, ModelKindOptions>;

export interface KnowledgeUploadPolicy {
  extensions: string[];
  accept: string;
  max_file_size_bytes: number;
  allow_any_extension?: boolean;
}

export interface KnowledgeBaseFile {
  /** POSIX path relative to the KB's raw/ root (may include folders). */
  name: string;
  /** "folder" entries are organizational only; default "file". */
  type?: "file" | "folder";
  size?: number;
  modified?: number;
  mime_type?: string | null;
}

const IMAGE_UPLOAD_EXTENSIONS = [
  ".bmp",
  ".gif",
  ".jpeg",
  ".jpg",
  ".png",
  ".tif",
  ".tiff",
  ".webp",
];

const IMAGE_UPLOAD_MIME_TYPES = [
  "image/bmp",
  "image/gif",
  "image/jpeg",
  "image/png",
  "image/tiff",
  "image/webp",
];

function normalizeUploadPolicy(data: unknown): KnowledgeUploadPolicy {
  const payload = data as Partial<KnowledgeUploadPolicy> | null | undefined;
  const allowAnyExtension = payload?.allow_any_extension === true;
  const extensions = Array.from(
    new Set([
      ...(allowAnyExtension
        ? []
        : Array.isArray(payload?.extensions)
          ? payload.extensions
          : []),
      ...(allowAnyExtension ? [] : IMAGE_UPLOAD_EXTENSIONS),
    ]),
  ).sort();
  const serverAccept =
    typeof payload?.accept === "string"
      ? payload.accept
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean)
      : [];
  const accept = allowAnyExtension
    ? ""
    : Array.from(
        new Set([...serverAccept, ...extensions, ...IMAGE_UPLOAD_MIME_TYPES]),
      ).join(",");

  return {
    extensions,
    accept,
    allow_any_extension: allowAnyExtension,
    max_file_size_bytes:
      typeof payload?.max_file_size_bytes === "number"
        ? payload.max_file_size_bytes
        : 200 * 1024 * 1024,
  };
}

export async function listKnowledgeBases(options?: {
  force?: boolean;
  library?: boolean;
}) {
  return withClientCache<KnowledgeBaseSummary[]>(
    `${KNOWLEDGE_CACHE_PREFIX}list:${options?.library || inKnowledgeLibrary() ? "library" : "workspace"}`,
    async () => {
      const response = await apiFetch(
        apiUrl(
          options?.library
            ? "/api/knowledge-bases/list?resource_library=true"
            : "/api/knowledge-bases/list",
        ),
        {
          cache: "no-store",
        },
      );
      if (!response.ok) {
        throw new Error(
          await readErrorDetail(response, "Failed to list knowledge bases"),
        );
      }
      const data = await response.json();
      return Array.isArray(data)
        ? data
        : Array.isArray(data?.knowledge_bases)
          ? data.knowledge_bases
          : [];
    },
    {
      force: options?.force,
    },
  );
}

export async function listRagProviders(options?: { force?: boolean }) {
  return withClientCache<RagProviderSummary[]>(
    `${KNOWLEDGE_CACHE_PREFIX}providers`,
    async () => {
      const response = await apiFetch(
        apiUrl("/api/knowledge-bases/rag-providers"),
        {
          cache: "no-store",
        },
      );
      if (!response.ok) {
        throw new Error(
          await readErrorDetail(response, "Failed to list RAG providers"),
        );
      }
      const data = await response.json();
      return Array.isArray(data?.providers) ? data.providers : [];
    },
    {
      force: options?.force,
    },
  );
}

export async function getKnowledgeUploadPolicy(options?: { force?: boolean }) {
  return withClientCache<KnowledgeUploadPolicy>(
    `${KNOWLEDGE_CACHE_PREFIX}upload-policy`,
    async () => {
      const response = await apiFetch(
        apiUrl("/api/knowledge-bases/supported-file-types"),
        {
          cache: "no-store",
        },
      );
      if (!response.ok) {
        throw new Error(
          await readErrorDetail(response, "Failed to load upload policy"),
        );
      }
      const data = await response.json();
      return normalizeUploadPolicy(data);
    },
    {
      force: options?.force,
    },
  );
}

export function invalidateKnowledgeCaches() {
  invalidateClientCache(KNOWLEDGE_CACHE_PREFIX);
}

const PAGEINDEX_CONFIG_PATH =
  "/api/knowledge-bases/rag-pipelines/pageindex/config";

const IMA_CONFIG_PATH = "/api/knowledge-bases/rag-pipelines/ima/config";

const LLAMAINDEX_CONFIG_PATH =
  "/api/knowledge-bases/rag-pipelines/llamaindex/config";

async function getEngineConfig<T>(
  provider: string,
  cacheKey: string,
  options?: { force?: boolean },
): Promise<T> {
  return withClientCache<T>(
    `${KNOWLEDGE_CACHE_PREFIX}${cacheKey}`,
    async () => {
      const response = await apiFetch(
        apiUrl(`/api/knowledge-bases/rag-pipelines/${provider}/config`),
        { cache: "no-store" },
      );
      if (!response.ok) {
        throw new Error(
          await readErrorDetail(response, `Failed to read ${provider} config`),
        );
      }
      return (await response.json()) as T;
    },
    { force: options?.force, ttlMs: 15_000 },
  );
}

async function updateEngineConfig<T>(
  provider: string,
  payload: Record<string, unknown>,
): Promise<T> {
  const res = await apiFetch(
    apiUrl(`/api/knowledge-bases/rag-pipelines/${provider}/config`),
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(res, `Failed to update ${provider} config`),
    );
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as T;
}

function withDockerUpgradeHint(
  detail: string,
  status: number,
  action: string,
): string {
  if (status === 404 && detail.trim().toLowerCase() === "not found") {
    return `${action} endpoint not found (404). The web UI may be newer than the backend API. If using Docker, pull and recreate the container, then retry.`;
  }
  return detail;
}

export interface KnowledgeTaskResponse {
  id?: string;
  task_id?: string;
  message?: string;
  noop?: boolean;
}

export async function readErrorDetail(
  res: Response,
  fallback: string,
): Promise<string> {
  try {
    const body = await res.json();
    if (body?.detail) return String(body.detail);
  } catch {
    // body wasn't JSON; fall through
  }
  return fallback;
}

// A folder upload's File objects carry `webkitRelativePath` (e.g.
// "Papers/2024/a.pdf"); single-file picks leave it "". We forward it as
// `rel_paths` so the backend preserves the folder layout under raw/.
function appendFilesWithPaths(form: FormData, files: File[]): void {
  files.forEach((file) => {
    form.append("files", file);
    form.append("rel_paths", file.webkitRelativePath || "");
  });
}

export async function createKnowledgeBase(payload: {
  name: string;
  provider: string;
  files: File[];
  storageWorkspaceId?: string;
  pageindexMode?: "flash" | "standard";
  searchMode?: string;
  embeddingModel?: EmbeddingModelSelection;
}): Promise<KnowledgeTaskResponse> {
  const form = new FormData();
  form.append("name", payload.name);
  form.append("rag_provider", payload.provider);
  if (payload.storageWorkspaceId !== undefined)
    form.append("storage_workspace_id", payload.storageWorkspaceId);
  if (payload.pageindexMode) {
    form.append("pageindex_mode", payload.pageindexMode);
  }
  if (payload.searchMode) form.append("search_mode", payload.searchMode);
  if (payload.embeddingModel)
    form.append("embedding_model", JSON.stringify(payload.embeddingModel));
  appendFilesWithPaths(form, payload.files);

  const res = await apiFetch(apiUrl("/api/knowledge-bases"), {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(res, "Failed to create knowledge base"),
    );
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as KnowledgeTaskResponse;
}

export interface KiwixArticle {
  title: string;
  article_path: string;
  excerpt: string;
}

export interface KiwixArchive {
  zim_name: string;
  title: string;
}

export async function listKiwixArchives(serverUrl: string, query = ""): Promise<KiwixArchive[]> {
  const path = `/api/knowledge-bases/kiwix-catalog?server_url=${encodeURIComponent(serverUrl)}&q=${encodeURIComponent(query)}`;
  const res = await apiFetch(apiUrl(path), { cache: "no-store" });
  if (!res.ok) throw new Error(await readErrorDetail(res, "Could not browse Kiwix archives"));
  const body = (await res.json()) as { archives: KiwixArchive[] };
  return body.archives;
}

export async function probeKiwix(payload: {
  serverUrl: string;
  zimName: string;
}): Promise<{ ok: boolean; title: string; zim_name: string }> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/probe-kiwix"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ server_url: payload.serverUrl, zim_name: payload.zimName }),
  });
  if (!res.ok) throw new Error(await readErrorDetail(res, "Could not reach Kiwix archive"));
  return (await res.json()) as { ok: boolean; title: string; zim_name: string };
}

export async function connectKiwix(payload: {
  name: string;
  serverUrl: string;
  zimName: string;
}): Promise<void> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/connect-kiwix"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: payload.name,
      server_url: payload.serverUrl,
      zim_name: payload.zimName,
    }),
  });
  if (!res.ok) throw new Error(await readErrorDetail(res, "Could not connect Kiwix archive"));
  invalidateKnowledgeCaches();
}

export async function searchKiwixArticles(kbRef: string, query: string): Promise<KiwixArticle[]> {
  const path = `/api/knowledge-bases/kiwix-articles?kb_ref=${encodeURIComponent(kbRef)}&q=${encodeURIComponent(query)}`;
  const res = await apiFetch(apiUrl(path), { cache: "no-store" });
  if (!res.ok) throw new Error(await readErrorDetail(res, "Kiwix search failed"));
  const body = (await res.json()) as { articles: KiwixArticle[] };
  return body.articles;
}

export async function importKiwixArticle(payload: {
  kbRef: string;
  articlePath: string;
  title: string;
}): Promise<{ workspace: { workspace_id: string } }> {
  const res = await apiFetch(baseApiUrl("/api/reading/library/import-zim-article"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      kb_ref: payload.kbRef,
      article_path: payload.articlePath,
      title: payload.title,
    }),
  });
  if (!res.ok) throw new Error(await readErrorDetail(res, "Could not open Kiwix article"));
  return (await res.json()) as { workspace: { workspace_id: string } };
}

export async function connectObsidianVault(payload: {
  name: string;
  vaultPath: string;
}): Promise<{ status: string; name: string; vault_path: string }> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/connect-obsidian"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: payload.name, vault_path: payload.vaultPath }),
  });
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(res, "Failed to connect Obsidian vault"),
    );
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as {
    status: string;
    name: string;
    vault_path: string;
  };
}

export async function connectMarginNote4Library(payload: {
  name: string;
  description?: string;
}): Promise<{ status: string; name: string; db_path?: string }> {
  const res = await apiFetch(
    apiUrl("/api/knowledge-bases/connect-marginnote4"),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // `db_path` is deliberately not sent: leaving it blank keeps one rule for
      // where the store lives (derived from the name), which is what lets the
      // pairing endpoints, the Add-on's syncs and the capability binding agree.
      body: JSON.stringify({
        name: payload.name,
        description: payload.description ?? "",
      }),
    },
  );
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(res, "Failed to connect MarginNote 4 library"),
    );
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as {
    status: string;
    name: string;
    db_path?: string;
  };
}

export interface LinkedFolderProbe {
  /** Whether the folder holds a ready index for the chosen engine. */
  ok: boolean;
  provider: string;
  external_path: string;
  version: string | null;
  doc_count: number | null;
  embedding: {
    /** null when compatibility could not be verified. */
    compatible: boolean | null;
    index_model: string | null;
    current_model: string | null;
  };
  warnings: string[];
  /** Set when the folder cannot be linked at all (no index, wrong engine, …). */
  error: string | null;
}

export interface LinkedFolderInfo {
  id: string;
  path: string;
  added_at: string;
  file_count: number;
  last_sync: string | null;
}

export interface SyncFolderResponse {
  message: string;
  folder_path?: string | null;
  files: string[];
  new_files: number;
  modified_files: number;
  file_count: number;
  task_id: string | null;
}

export async function probeLinkedFolder(payload: {
  folderPath: string;
  provider: string;
}): Promise<LinkedFolderProbe> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/probe-folder"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      folder_path: payload.folderPath,
      rag_provider: payload.provider,
    }),
  });
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, "Failed to inspect folder"));
  }
  return (await res.json()) as LinkedFolderProbe;
}

export async function connectLinkedFolder(payload: {
  name: string;
  folderPath: string;
  provider: string;
}): Promise<{
  status: string;
  name: string;
  external_path: string;
  rag_provider: string;
  warnings: string[];
}> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/connect-folder"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: payload.name,
      folder_path: payload.folderPath,
      rag_provider: payload.provider,
    }),
  });
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, "Failed to link folder"));
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as {
    status: string;
    name: string;
    external_path: string;
    rag_provider: string;
    warnings: string[];
  };
}

export interface LightRagServerProbe {
  /** Reachable, a LightRAG server, and (if required) the API key is accepted. */
  ok: boolean;
  base_url: string;
  reachable: boolean;
  auth_required: boolean;
  auth_ok: boolean;
  core_version: string | null;
  api_version: string | null;
  /** Set when the server can't be connected (unreachable, bad key, …). */
  error: string | null;
}

export interface WeKnoraProbe {
  ok: boolean;
  base_url: string;
  knowledge_base_id: string;
  reachable: boolean;
  credentials_ok: boolean;
  knowledge_base_found: boolean;
  knowledge_base_name: string | null;
  error: string | null;
}

export interface ImaKnowledgeBasePage {
  knowledge_bases: ImaKnowledgeBaseOption[];
  next_cursor: string;
  is_end: boolean;
}

export interface ImaProbe {
  knowledge_base_id: string;
  ok: boolean;
  credentials_ok: boolean;
  knowledge_base_name: string | null;
  description: string | null;
  error: string | null;
}

export async function listImaKnowledgeBases(payload: {
  /** Empty falls back to the account credentials stored on the engine page. */
  clientId?: string;
  apiKey?: string;
  cursor?: string;
  limit?: number;
}): Promise<ImaKnowledgeBasePage> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/list-ima"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      client_id: payload.clientId ?? "",
      api_key: payload.apiKey ?? "",
      cursor: payload.cursor ?? "",
      limit: payload.limit ?? 20,
    }),
    skipAuthRedirect: true,
  });
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(res, "Failed to read Tencent IMA knowledge bases"),
    );
  }
  return (await res.json()) as ImaKnowledgeBasePage;
}

export async function probeImaKnowledgeBase(payload: {
  clientId?: string;
  apiKey?: string;
  knowledgeBaseId: string;
}): Promise<ImaProbe> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/probe-ima"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      client_id: payload.clientId ?? "",
      api_key: payload.apiKey ?? "",
      knowledge_base_id: payload.knowledgeBaseId,
    }),
    skipAuthRedirect: true,
  });
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(res, "Failed to verify Tencent IMA knowledge base"),
    );
  }
  return (await res.json()) as ImaProbe;
}

export async function connectImaKnowledgeBase(payload: {
  name: string;
  /** Empty binds the KB to the account credentials instead of pinning a copy. */
  clientId?: string;
  apiKey?: string;
  knowledgeBaseId: string;
}): Promise<{
  status: string;
  name: string;
  knowledge_base_id: string;
  rag_provider: string;
}> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/connect-ima"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: payload.name,
      client_id: payload.clientId ?? "",
      api_key: payload.apiKey ?? "",
      knowledge_base_id: payload.knowledgeBaseId,
    }),
    skipAuthRedirect: true,
  });
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(
        res,
        "Failed to connect Tencent IMA knowledge base",
      ),
    );
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as {
    status: string;
    name: string;
    knowledge_base_id: string;
    rag_provider: string;
  };
}

export async function probeWeKnora(payload: {
  serverUrl: string;
  apiKey: string;
  knowledgeBaseId: string;
}): Promise<WeKnoraProbe> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/probe-weknora"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      server_url: payload.serverUrl,
      api_key: payload.apiKey,
      knowledge_base_id: payload.knowledgeBaseId,
    }),
  });
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, "Failed to reach WeKnora"));
  }
  return (await res.json()) as WeKnoraProbe;
}

export async function connectWeKnora(payload: {
  name: string;
  serverUrl: string;
  apiKey: string;
  knowledgeBaseId: string;
}): Promise<{
  status: string;
  name: string;
  server_url: string;
  knowledge_base_id: string;
  rag_provider: string;
}> {
  const res = await apiFetch(apiUrl("/api/knowledge-bases/connect-weknora"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: payload.name,
      server_url: payload.serverUrl,
      api_key: payload.apiKey,
      knowledge_base_id: payload.knowledgeBaseId,
    }),
  });
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, "Failed to connect WeKnora"));
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as {
    status: string;
    name: string;
    server_url: string;
    knowledge_base_id: string;
    rag_provider: string;
  };
}

export async function setDefaultKnowledgeBase(name: string): Promise<void> {
  const res = await apiFetch(
    apiUrl(`/api/knowledge-bases/default/${encodeURIComponent(name)}`),
    {
      method: "PUT",
    },
  );
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, "Failed to set default"));
  }
  invalidateKnowledgeCaches();
}

export interface LightRagRebuildConfig {
  fingerprint: string;
  indexing_policy: import("@/lib/knowledge-helpers").LightRagIndexingPolicy;
  embedding: { model: string; dimension: number };
  embedding_selection?: EmbeddingModelSelection | null;
}

export async function getReindexConfig(
  name: string,
  embeddingModel?: EmbeddingModelSelection,
): Promise<LightRagRebuildConfig> {
  const query = embeddingModel
    ? `?${new URLSearchParams({ embedding_model: JSON.stringify(embeddingModel) })}`
    : "";
  const res = await apiFetch(
    apiUrl(
      `/api/knowledge-bases/${encodeURIComponent(name)}/reindex-config${query}`,
    ),
    { cache: "no-store" },
  );
  if (!res.ok)
    throw new Error(
      await readErrorDetail(res, "Failed to load rebuild configuration"),
    );
  return (await res.json()) as LightRagRebuildConfig;
}

export async function reindexKnowledgeBase(
  name: string,
  configFingerprint?: string,
  embeddingModel?: EmbeddingModelSelection,
): Promise<KnowledgeTaskResponse> {
  const request: RequestInit = { method: "POST" };
  if (configFingerprint || embeddingModel) {
    const form = new FormData();
    if (configFingerprint) form.append("config_fingerprint", configFingerprint);
    if (embeddingModel)
      form.append("embedding_model", JSON.stringify(embeddingModel));
    request.body = form;
  }
  const res = await apiFetch(
    apiUrl(`/api/knowledge-bases/${encodeURIComponent(name)}/reindex`),
    request,
  );
  if (!res.ok) {
    const detail = await readErrorDetail(
      res,
      `Re-index failed (${res.status})`,
    );
    throw new Error(
      withDockerUpgradeHint(detail, res.status, "Knowledge re-index"),
    );
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as KnowledgeTaskResponse;
}

export async function retryKnowledgeBase(
  name: string,
): Promise<KnowledgeTaskResponse> {
  const res = await apiFetch(
    apiUrl(`/api/knowledge-bases/${encodeURIComponent(name)}/retry`),
    {
      method: "POST",
    },
  );
  if (!res.ok) {
    const detail = await readErrorDetail(res, `Retry failed (${res.status})`);
    throw new Error(
      withDockerUpgradeHint(detail, res.status, "Knowledge retry"),
    );
  }
  invalidateKnowledgeCaches();
  return (await res.json()) as KnowledgeTaskResponse;
}

/**
 * Deletes by name in the body, not in the path.
 *
 * A name registered before the `register_*` methods validated one can contain
 * a `/`. uvicorn decodes `%2F` back to a separator before routing, so the
 * path route cannot match such a name and answers 404 — leaving a KB that is
 * listed but not removable from the UI. A body has no such limit, so this is
 * the one delete that reaches every registered entry.
 */
export async function deleteKnowledgeBase(name: string): Promise<void> {
  const res = await apiFetch(apiUrl(`/api/knowledge-bases/delete`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  if (!res.ok) {
    throw new Error(
      await readErrorDetail(res, `Delete failed (${res.status})`),
    );
  }
  invalidateKnowledgeCaches();
}

// ── GitHub sources ───────────────────────────────────────────────────

export interface GitHubSource {
  id: string;
  repo: string;
  branch: string;
  path: string;
  glob: string;
  enabled: boolean;
  last_synced_sha: string;
  last_synced_at: string;
  last_sync_status: string;
  last_sync_error: string | null;
  files_synced: number;
  added_at: string;
}

export interface AddGitHubSourcePayload {
  repo: string;
  branch?: string;
  path?: string;
  glob?: string;
}

export interface GitHubSyncResult {
  source_id: string;
  repo: string;
  ok: boolean;
  skipped: boolean;
  files_added: number;
  files_updated: number;
  files_removed: number;
  error: string | null;
}

// ── Web sources ──────────────────────────────────────────────────────

export interface BilingualPairing {
  pairing_id: string;
  source_url: string;
  target_url: string;
  source_file: string;
  target_file: string;
  source_lang: string;
  target_lang: string;
  pairing_method: string;
  updated_at?: number;
}

export interface WebSource {
  id: string;
  url: string;
  max_depth: number;
  max_pages: number;
  enabled: boolean;
  auto_sync_enabled: boolean;
  sync_interval_hours: number;
  page_count: number;
  last_synced_at: string;
  last_sync_status: string;
  last_sync_error: string | null;
  added_at: string;
  bilingual_pairings?: BilingualPairing[];
}

export interface AddWebSourcePayload {
  url: string;
  max_depth?: number;
  max_pages?: number;
}

export interface WebSyncSourceResult {
  source_id: string;
  url: string;
  ok: boolean;
  page_count: number;
  pages_added: number;
  pages_updated: number;
  pages_removed: number;
  pages_unchanged: number;
  error: string | null;
}

export interface WebSyncResult {
  ok: boolean;
  message: string;
  results: WebSyncSourceResult[];
}

export interface WebSourceSyncJob {
  owner_id: string;
  kb_name: string;
  source_id: string;
  state: string;
  next_run_at: number;
  last_run_at?: number | null;
  attempt: number;
  error?: string | null;
  cancel_requested: boolean;
}

export interface WebSourceSchedulePayload {
  auto_sync_enabled: boolean;
  sync_interval_hours: number;
}
