/**
 * Shared error helpers (#895). Consolidates the `extractErrorMessage` copy
 * that was duplicated across ~10 magic/ritual dialogs, plus the api-layer
 * `{detail}` parse-and-throw pattern: `readErrorDetail` is the single home for
 * the per-module `parseErrorDetail` copies, swept onto it in #1195.
 *
 * 2026-07 audit: errors thrown here are now `ApiError`s carrying the HTTP
 * status and any DRF field errors, so downstream code can distinguish 4xx
 * from 5xx (React Query's retry policy skips 4xx) and dialogs can surface
 * per-field validation detail instead of a generic string.
 */

/** Best-effort human-readable message from an unknown thrown value. */
export function extractErrorMessage(error: unknown, fallback = 'Something went wrong.'): string {
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

/**
 * A non-ok API response, preserving what the generic string-throw pattern
 * discarded: the HTTP status, the DRF `{detail}`, and DRF field-validation
 * errors (`{field: ["msg", …]}`). `message` is always human-readable — the
 * detail when present, else the field errors' sentences, else the caller's
 * fallback — so existing `err.message` render sites keep working unchanged.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string | null;
  readonly fieldErrors: Record<string, string[]> | null;

  constructor(
    message: string,
    opts: { status: number; detail?: string | null; fieldErrors?: Record<string, string[]> | null }
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = opts.status;
    this.detail = opts.detail ?? null;
    this.fieldErrors = opts.fieldErrors ?? null;
  }
}

/**
 * The sentences of a DRF error body, joined as a reader reads them. No field name is put in
 * front: the server names the thing in words (`web.api.exceptions.plain_errors`), and the
 * key is a name in the code.
 */
function joinSentences(fieldErrors: Record<string, string[]>): string {
  return Object.values(fieldErrors)
    .flat()
    .map((sentence) => sentence.trim())
    .filter(Boolean)
    .map((sentence, i, all) =>
      i < all.length - 1 && !/[.!?]["']?$/.test(sentence) ? `${sentence}.` : sentence
    )
    .join(' ');
}

/**
 * Every sentence under one key: a string, a list of strings, or the object a nested
 * serializer field files its refusals in (`{draft_data: {enemy: "..."}}`).
 */
function sentencesOf(value: unknown): string[] {
  if (typeof value === 'string') return [value];
  if (Array.isArray(value)) {
    return value.every((v) => typeof v === 'string') ? (value as string[]) : [];
  }
  if (value && typeof value === 'object') return Object.values(value).flatMap(sentencesOf);
  return [];
}

/**
 * Collect DRF validation errors (`{field: ["msg", ...]}`, incl.
 * `non_field_errors`) from a parsed response body. Returns `null` when no
 * field-level errors are present (e.g. a bare `{detail}` or empty body).
 */
function collectFieldErrors(body: Record<string, unknown>): Record<string, string[]> | null {
  const collected: Record<string, string[]> = {};
  for (const [key, value] of Object.entries(body)) {
    // One word under a top-level key is a code or a value, and no sentence.
    if (typeof value === 'string' && !/\S\s+\S/.test(value)) continue;
    const sentences = sentencesOf(value);
    if (sentences.length > 0) collected[key] = sentences;
  }
  return Object.keys(collected).length > 0 ? collected : null;
}

/**
 * Parse a DRF error body (already awaited) into `{detail, fieldErrors}`.
 * The `{detail}` string wins when present; otherwise DRF field-validation
 * errors are collected. Returns both `null` for non-object/empty bodies.
 */
function parseErrorBody(data: unknown): {
  detail: string | null;
  fieldErrors: Record<string, string[]> | null;
} {
  if (!data || typeof data !== 'object') return { detail: null, fieldErrors: null };
  // A serializer `ValidationError("...")` raised with a plain string arrives as a bare list
  // of sentences, with no key at all (#5326: a refused training allocation).
  if (Array.isArray(data)) {
    const sentences = data.filter((v): v is string => typeof v === 'string' && v.trim() !== '');
    return { detail: sentences.length > 0 ? sentences.join(' ') : null, fieldErrors: null };
  }
  const body = data as Record<string, unknown>;
  if (typeof body.detail === 'string' && body.detail.trim()) {
    return { detail: body.detail, fieldErrors: null };
  }
  return { detail: null, fieldErrors: collectFieldErrors(body) };
}

/**
 * Parse a non-ok DRF Response and throw an `ApiError` carrying status,
 * `{detail}`, and any field-validation errors. The thrown message prefers
 * detail, then the field errors' sentences, then `fallback`.
 */
export async function throwApiError(res: Response, fallback: string): Promise<never> {
  let detail: string | null = null;
  let fieldErrors: Record<string, string[]> | null = null;
  try {
    const data: unknown = await res.json();
    ({ detail, fieldErrors } = parseErrorBody(data));
  } catch {
    // body wasn't JSON; keep the fallback
  }
  const message = detail ?? ((fieldErrors && joinSentences(fieldErrors)) || fallback);
  throw new ApiError(message, { status: res.status, detail, fieldErrors });
}

/**
 * Parse a non-ok DRF Response's `{detail}` and throw an error carrying it,
 * falling back to `fallback` when the body is missing/blank/non-JSON.
 * (Alias of `throwApiError` — kept for its many existing call sites; both
 * now throw status-carrying `ApiError`s with field-error flattening.)
 */
export async function readErrorDetail(res: Response, fallback: string): Promise<never> {
  return throwApiError(res, fallback);
}

/**
 * Parsed `POST /api/actions/characters/{id}/dispatch/` response body — the
 * two fields every dispatch caller needs to decide success vs. rejection.
 */
export interface DispatchResultBody {
  /**
   * `DispatchActionView` always resolves HTTP 200 for a business-rule
   * `ActionResult`, success or failure — only a structural ref error is a
   * 400. So `success === false` (not `res.ok`) is the wire signal that
   * distinguishes an honest rejection from a real success; `true`/`null`/
   * `undefined` all read as success (`null` covers a deferred dispatch or a
   * backend with no boolean-success notion).
   */
  success: boolean | null;
  message: string | undefined;
  /**
   * The `ActionResult.data` payload, when the action returned one (e.g. a
   * newly created session/stake id). Optional — most dispatch callers only
   * need `success`/`message`; trade's propose/stage actions read this to
   * learn the id the server minted (#2990).
   */
  data: Record<string, unknown> | undefined;
}

/**
 * Parse a dispatch-endpoint response body into `{success, message}`,
 * swallowing a non-JSON body as `{success: null, message: undefined}`.
 * Callers combine this with `!res.ok` to throw on either a structural error
 * or a business-rule rejection — see `dispatchTreasuryResult` (the #2992
 * reference fix in `@/covenants/api.ts`) for the throw-and-fallback shape.
 * Hoisted here (#3155) so every dispatch caller that reduces the response to
 * a single message string shares one parse, instead of re-copying it per
 * module.
 */
export async function parseDispatchBody(res: Response): Promise<DispatchResultBody> {
  try {
    const body = (await res.json()) as {
      detail?: string;
      message?: string | null;
      success?: boolean | null;
      data?: Record<string, unknown> | null;
    };
    return {
      success: body.success ?? null,
      message: body.detail ?? body.message ?? undefined,
      data: body.data ?? undefined,
    };
  } catch {
    return { success: null, message: undefined, data: undefined };
  }
}
