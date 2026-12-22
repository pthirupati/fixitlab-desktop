/**
 * Which prompt-engineering scenarios open the PromptPlayground, and which open the code IDE.
 *
 * The legacy lessons carry `coding_spec.kind === 'prompt'` and a `prompt_config` (rubric-scored in the playground).
 * The pe-* labs carry real files (a PROMPT template plus the stub model) and are graded by running the prompt through
 * the stub on the server, so they must open the code IDE even though their technology is prompt-engineering.
 *
 * The lab-session payload exposes `coding_kind` (the spec's kind) but not the spec itself, so the kind decides whenever
 * it is present; the technology/file fallback only applies to payloads that carry no kind at all.
 */
export function isPromptPlaygroundLab(scenario) {
  if (!scenario?.coding_mode) return false
  const kind = scenario?.coding_kind || scenario?.coding_spec?.kind || ''
  if (kind) return kind === 'prompt'
  if (scenario?.technology?.slug !== 'prompt-engineering') return false
  const files = scenario?.coding_spec?.files
  return !(Array.isArray(files) && files.length > 0)
}
