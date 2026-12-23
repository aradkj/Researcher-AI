export type HealthStatus = "healthy" | "degraded" | "unhealthy" | "unconfigured";

export interface ComponentHealth {
  status: HealthStatus;
  message: string | null;
  latency_ms: number | null;
  details: Record<string, unknown>;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface ExecutionEvent {
  id: string;
  task_id: string | null;
  agent_id: string | null;
  event_type: string;
  stage: string;
  severity: "info" | "warning" | "error" | "debug" | string;
  message: string;
  payload_json: Record<string, unknown>;
  created_at: string;
  event_seq?: number | null;
}

export interface ReportSummary {
  id: string;
  task_id: string;
  title: string;
  question: string;
  executive_summary: string;
  confidence_level: string;
  confidence_score: number;
  sources_count: number;
  findings_count: number;
  generated_at: string;
}

export interface ExtractionMetrics {
  duplicate_findings_removed?: number;
  truncated_sources_count?: number;
  extraction_failures?: string[];
  verbatim_exact_quotes_count?: number;
  normalized_quotes_count?: number;
  verified_quotes_count?: number;
  /** @deprecated Legacy alias for verified_quotes_count (exact + normalized). */
  exact_quotes_count?: number;
  approximate_quotes_count?: number;
  rejected_quotes_count?: number;
  excerpt_retries?: number;
  excerpt_retry_succeeded?: number;
}

export interface QueryMetadataItem {
  query: string;
  language: "fa" | "en" | "mixed" | "unknown" | string;
  origin: "original" | "original_variant" | "english_equivalent" | "follow_up" | string;
  subquestion: string;
  provider: string;
  outcome: string;
}

export interface ReportDetail extends ReportSummary {
  methodology: string;
  markdown_content: string;
  html_content: string;
  report_json: Record<string, unknown>;
  markdown_path: string | null;
  html_path: string | null;
  json_path: string | null;
}

export interface DashboardOverview {
  system_status: "healthy" | "degraded" | "unhealthy";
  backend_health: ComponentHealth;
  database_health: ComponentHealth;
  ollama_health: ComponentHealth;
  search_health: ComponentHealth;
  active_model: string;
  available_models_count: number;
  total_tasks: number;
  pending_tasks: number;
  queued_tasks?: number;
  running_tasks: number;
  completed_tasks: number;
  failed_tasks: number;
  cancelled_tasks: number;
  total_reports: number;
  total_sources: number;
  recent_activity: ExecutionEvent[];
  recent_reports: ReportSummary[];
  task_status_series: Array<{ status: string; count: number }>;
}

export interface AgentConfiguration {
  id: string;
  config_version: number;
  is_active: boolean;
  system_prompt: string;
  max_iterations: number;
  max_subquestions: number;
  max_searches: number;
  max_sources: number;
  temperature: string;
  parameters_json: Record<string, unknown>;
  created_at: string;
}

export interface AgentRecord {
  id: string;
  slug: string;
  name: string;
  description: string;
  agent_type: string;
  status: string;
  enabled: boolean;
  default_model: string;
  version: string;
  created_at: string;
  updated_at: string;
  active_configuration: AgentConfiguration | null;
}

export interface TaskExecution {
  id: string;
  attempt_number: number;
  status: string;
  stage_reached: string;
  model_used: string;
  search_provider_used: string;
  searches_executed: number;
  sources_collected: number;
  findings_extracted: number;
  duration_ms: number | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface ResearchSession {
  id: string;
  thread_id: string;
  current_node: string;
  subquestions_json: string[];
  research_plan_json: Record<string, unknown>;
  gaps_json: string[];
  contradictions_json: string[];
  iteration_count: number;
}

export interface SourceRecord {
  id: string;
  task_id: string;
  title: string;
  url: string;
  domain: string;
  provider: string;
  query_used: string;
  snippet: string;
  evidence_summary: string;
  quality_score: number;
  status: string;
  http_status: number | null;
  error_reason: string | null;
  retrieved_at: string;
}

export interface FindingRecord {
  id: string;
  task_id: string;
  source_id: string | null;
  subquestion: string;
  claim: string;
  evidence_excerpt: string;
  claim_type: string;
  confidence: number;
  contradicts_other: boolean;
}

export interface ResearchTaskSummary {
  id: string;
  agent_id: string | null;
  title: string;
  question: string;
  status: string;
  current_stage: string;
  progress: number;
  model_name: string;
  search_provider: string;
  research_depth: string;
  max_iterations: number;
  max_searches: number;
  max_sources: number;
  iterations_completed: number;
  error_message: string | null;
  cancel_requested: boolean;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface RateLimiterProviderStats {
  acquisition_attempts?: number;
  acquired_count?: number;
  released_count?: number;
  wait_count?: number;
  rejected_count?: number;
  timeout_count?: number;
  cancelled_count?: number;
  failed_count?: number;
  total_wait_ms?: number;
  max_wait_ms?: number;
  active_count?: number;
  waiting_count?: number;
}

export interface RateLimiterDiagnostics {
  scope?: "task" | "shared_process" | string;
  task_id?: string;
  max_concurrency?: number;
  min_interval_seconds?: number;
  providers?: Record<string, RateLimiterProviderStats>;
}

export interface RetryDiagnostics {
  retry_count?: number;
  retry_wait_ms?: number;
  max_retry_wait_ms?: number;
}

export interface ExecutionMetaDiagnostics {
  iteration?: number;
  stage?: string;
  partial?: boolean;
  cancelled?: boolean;
}

export interface SearchDiagnostics {
  planned_count?: number;
  initial_planned_count?: number;
  follow_up_count?: number;
  executed_count?: number;
  ok_count?: number;
  empty_count?: number;
  failed_count?: number;
  cancelled_count?: number;
  skipped_count?: number;
  skipped_queries?: string[];
  duplicate_hits_skipped?: number;
  unique_canonical_urls?: number;
  unique_registrable_domains?: number;
  fallback_used_count?: number;
  retry_count?: number;
  retry_wait_ms?: number;
  configured_provider?: string;
  actual_providers?: string[];
  total_duration_ms?: number;
  coverage_complete?: boolean;
  partial_execution?: boolean;
  rate_limiter?: RateLimiterDiagnostics;
}

export interface SourceCollectionDiagnostics {
  raw_results_count?: number;
  invalid_candidates_count?: number;
  unique_candidates_count?: number;
  total_sources?: number;
  active_sources_count?: number;
  new_sources?: number;
  retrieval_attempts?: number;
  fetched_count?: number;
  extraction_succeeded_count?: number;
  fetch_failed_count?: number;
  blocked_count?: number;
  blocked_this_batch?: number;
  empty_count?: number;
  truncated_count?: number;
  duplicate_sources_skipped?: number;
  skipped_budget_count?: number;
  total_duration_ms?: number;
  partial_acquisition?: boolean;
}

export interface TerminalDiagnostics {
  execution_status?: string;
  stop_reason?: string;
  research_outcome?: string;
  completion_summary?: string;
  duration_ms?: number;
}

export interface ExecutionDiagnostics {
  schema_version?: string;
  search?: SearchDiagnostics;
  source_collection?: SourceCollectionDiagnostics;
  rate_limiter?: RateLimiterDiagnostics;
  retry?: RetryDiagnostics;
  execution?: ExecutionMetaDiagnostics;
  terminal?: TerminalDiagnostics;
  [key: string]: unknown;
}

export interface ResearchTaskDetail extends ResearchTaskSummary {
  normalized_question: string;
  objective: string;
  metadata_json: Record<string, unknown>;
  execution_diagnostics?: ExecutionDiagnostics;
  stop_reason?: string | null;
  research_outcome?: string | null;
  executions: TaskExecution[];
  sessions: ResearchSession[];
  sources: SourceRecord[];
  findings: FindingRecord[];
  reports: ReportSummary[];
}

export interface CreateTaskPayload {
  title?: string;
  question: string;
  model_name?: string;
  search_provider?: "duckduckgo" | "tavily" | "brave" | "none";
  research_depth?: "quick" | "standard" | "deep";
  max_iterations?: number;
  max_searches?: number;
  max_sources?: number;
  auto_start?: boolean;
}

export interface ModelInfo {
  name: string;
  provider: string;
  family: string;
  parameter_size: string;
  quantization: string;
  size_bytes: number | null;
  is_available: boolean;
  is_default: boolean;
  num_ctx: number;
  last_verified_at: string | null;
  metadata_json: Record<string, unknown>;
}

export interface RunningModelInfo {
  name: string;
  model: string;
  size_bytes: number | null;
  size_vram_bytes: number | null;
  context_length: number | null;
  expires_at: string | null;
  parameter_size: string | null;
  quantization: string | null;
}

export interface ModelsStatus {
  ollama_connected: boolean;
  ollama_base_url: string;
  active_model: string;
  error: string | null;
  models: ModelInfo[];
  running_models: RunningModelInfo[];
}

export interface CheckpointStatus {
  resumable: boolean;
  reason: string;
  thread_id: string | null;
  checkpoint_id: string | null;
  current_stage: string | null;
}

export type MemoryCategory =
  | "research_fact"
  | "user_context"
  | "research_preference"
  | "project_context"
  | "temporary_context"
  | "system_summary";

export type MemoryProvenance = "user" | "research_task" | "system";
export type MemoryStatus = "active" | "archived";

export interface MemoryRecord {
  id: string;
  category: MemoryCategory;
  title: string;
  content: string;
  provenance: MemoryProvenance;
  source_ref: string;
  task_id: string | null;
  importance: number;
  status: MemoryStatus;
  expires_at: string | null;
  last_accessed_at: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface CreateMemoryPayload {
  category: MemoryCategory;
  title: string;
  content: string;
  provenance?: MemoryProvenance;
  source_ref?: string;
  task_id?: string | null;
  importance?: number;
  expires_at?: string | null;
}

export interface UpdateMemoryPayload {
  category?: MemoryCategory;
  title?: string;
  content?: string;
  source_ref?: string;
  importance?: number;
  expires_at?: string | null;
}

export interface ModelTestResult {
  success: boolean;
  model_name: string;
  response_text: string | null;
  latency_ms: number;
  error: string | null;
}

export interface SettingsData {
  ollama_base_url: string;
  ollama_default_model: string;
  ollama_request_timeout_seconds: number;
  ollama_num_ctx: number;
  search_provider: "duckduckgo" | "tavily" | "brave" | "none";
  search_timeout_seconds: number;
  search_max_results_per_query: number;
  tavily_configured: boolean;
  brave_configured: boolean;
  default_research_depth: "quick" | "standard" | "deep";
  max_research_iterations: number;
  max_subquestions: number;
  max_searches_per_task: number;
  max_sources_per_task: number;
  task_execution_timeout_seconds: number;
  max_concurrent_research_tasks?: number;
  max_concurrent_outbound_fetches?: number;
  log_level: "DEBUG" | "INFO" | "WARNING" | "ERROR";
  log_format: string;
  cors_origins: string[];
  backend_bind: string;
}
