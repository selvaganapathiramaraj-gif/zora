// Mirrors backend/app/agent/serialize.py and backend/app/web/stats.py (to_json).

export type Outcome = 'pass' | 'conditional' | 'fail'
export type Severity = 'high' | 'medium' | 'info'
export type Kind = 'explicit' | 'inferred' | 'assumption'

export interface FeatureRef {
  product: string
  feature: string
}

export interface Requirement {
  number: number
  text: string
  quote: string
  quote_found: boolean
  kind: Kind
  mandatory: boolean
  quantity: number | null
  quantity_unit: string | null
  features: FeatureRef[]
}

export interface Check {
  requirement: number
  feature: string
  outcome: Outcome
  reason: string
  unverified: boolean
  availability: string | null
  source_url: string | null
  verified_at: string | null
}

export interface PlanResult {
  plan: string
  plan_order: number
  outcome: Outcome
  checks: Check[]
  optional_checks: Check[]
}

export interface ProductResult {
  product: string
  mandatory: number[]
  optional: number[]
  recommended: string | null
  recommended_outcome: Outcome | null
  plans: PlanResult[]
}

export interface Notice {
  code: string
  message: string
  requirement: number | null
  severity: Severity
}

export interface EvidenceHit {
  product: string
  url: string
  heading_path: string | null
  similarity: number | null
  example_amounts: boolean
}

export interface Evidence {
  requirement: number
  good: boolean
  results: EvidenceHit[]
}

export interface Question {
  question: string
  why: string
}

export interface DataVersion {
  plan_facts: number
  plan_facts_needing_review: number
  latest_verified_at: string | null
  last_plan_facts_load: string | null
  last_documents_run: string | null
  last_embeddings_run: string | null
  llm_model: string
  embedding_model: string
  min_similarity: number | null
}

export interface Assessment {
  kind: 'assessment'
  notes_fingerprint: string
  created_at: string
  notices: Notice[]
  requirements: Requirement[]
  products: ProductResult[]
  evidence: Evidence[]
  questions: Question[]
  unknowns: string[]
  data_version: DataVersion
  timings: Record<string, number>
}

export type Route = 'zoho_question' | 'off_topic'

/** No draft: the router judged the text not to be client notes (serialize.routed_dict). */
export interface Routed {
  kind: 'routed'
  route: Route
  notes_fingerprint: string
  created_at: string
  notices: Notice[]
}

/** One plan's verified fact for a feature (serialize.answer_dict). Written by code, never the model. */
export interface AnswerPlanFact {
  plan: string
  availability: string
  limit_value: number | null
  limit_unit: string | null
  needs_review: boolean
  source_url: string | null
  verified_at: string
}

export interface AnswerSource {
  number: number
  product: string
  url: string
  title: string | null
  heading_path: string | null
  example_amounts: boolean
}

/** An answer to a question about Zoho, instead of a draft (serialize.answer_dict). */
export interface Answer {
  kind: 'answer'
  notes_fingerprint: string
  created_at: string
  notices: Notice[]
  good_evidence: boolean
  sentences: { text: string; sources: number[] }[]
  sources: AnswerSource[]
  facts: { product: string; feature: string; plans: AnswerPlanFact[] }[]
  timings: Record<string, number>
}

export type DraftResult = Assessment | Routed | Answer

export interface StatsRun {
  created_at: string
  status: 'succeeded' | 'routed' | 'answered' | 'failed'
  failed_step: string | null
  error_kind: string | null
  duration_seconds: number
  requirements: number | null
  unmapped: number | null
  evidence_weak: number | null
  notices: number
  results: { product: string; recommended: string | null; outcome: string }[]
  notes_fingerprint: string
}

export interface Stats {
  count: number
  failed: number
  routed: number
  answered?: number
  answered_without_evidence?: number
  failed_steps: Record<string, number>
  median_seconds: number | null
  median_extract: number | null
  requirements: number
  unmapped_share: number | null
  weak_evidence_share: number | null
  notices: { code: string; label: string; count: number }[]
  recommendations: { label: string; count: number }[]
  recent: StatsRun[]
}

export interface User {
  username: string
  display_name: string
}

export interface Health {
  status: 'ok' | 'degraded'
  database: boolean
  ollama: boolean
  llm_model?: boolean
  embedding_model?: boolean
}
