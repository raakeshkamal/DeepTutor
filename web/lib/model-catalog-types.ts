/** Shared catalog schema. Provider references extend legacy profiles without re-keying them. */
export type ProviderRef = {
  connection_id?: string;
  service?: ServiceName;
  profile_id?: string;
  binding?: string;
  default_base_url?: string;
};
export type ServiceName =
  | "llm"
  /** Same shape as `llm`; stands in for it on the calls DeepTutor makes itself. */
  | "task"
  | "embedding"
  | "search"
  | "tts"
  | "stt"
  | "imagegen"
  | "videogen";

/**
 * What the user declared about a model, overriding the built-in capability
 * tables. A missing key means "let DeepTutor decide".
 */
export type ModelCapabilities = {
  tools?: boolean;
  vision?: boolean;
  json_output?: boolean;
  reasoning?: boolean;
};

export type CatalogModel = {
  user_name?: string;
  provider_ref?: ProviderRef;
  id: string;
  name: string;
  model: string;
  managed_by?: string;
  capabilities?: ModelCapabilities;
  dimension?: string;
  send_dimensions?: boolean;
  supported_dimensions?: string;
  context_window?: string;
  context_window_tokens?: string | number;
  context_window_source?: string;
  context_window_detected_at?: string;
  reasoning_effort?: string;
  codex_supported_reasoning_levels?: string[];
  // Voice (TTS): free-form provider/model-specific voice string, e.g.
  // "alloy", "autumn", "model:voice". `response_format` is the TTS output
  // codec (mp3/wav/...) and is reused by imagegen ("url"/"b64_json").
  // `language` is an optional STT hint.
  voice?: string;
  speed?: string;
  sample_rate?: string;
  instructions?: string;
  resource_id?: string;
  request_timeout?: string | number;
  response_format?: string;
  language?: string;
  // Image generation: pixel size (e.g. "1024x1024"), quality, and style.
  size?: string;
  quality?: string;
  style?: string;
  // Video generation: aspect ratio (e.g. "16:9"), duration (seconds), resolution.
  aspect_ratio?: string;
  duration?: string;
  resolution?: string;
};

export type VoiceChoice = { id: string; label: string; languages?: string[] };
export type VoiceModelOption = {
  id: string;
  label: string;
  voices: VoiceChoice[];
  languages: VoiceChoice[];
  formats: string[];
  language_note?: string;
  configuration_note?: string;
  docs_url?: string;
  max_input_chars?: number;
  speed?: { min: number; max: number; step: number };
  sample_rates?: number[];
  instructions?: boolean;
};
export type VoiceOptions = {
  models: VoiceModelOption[];
  fallback: VoiceModelOption;
  docs_url: string;
};
