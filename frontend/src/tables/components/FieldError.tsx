import type { BulletinFieldErrors } from '../bulletinErrors';

/**
 * Render a single field's DRF error messages (2026-07 audit dedup).
 *
 * The bulletin/table forms all render the same `Array.isArray(errs[field]) &&
 * <p …>{errs[field].join(' ')}</p>` block per field plus a `non_field_errors`
 * + `detail` footer; SonarCloud flagged the copy-paste. This centralizes it.
 */
export function FieldError({
  errors,
  field,
  id,
  className = 'text-sm text-destructive',
}: {
  errors: BulletinFieldErrors;
  field: string;
  id?: string;
  className?: string;
}) {
  const value = errors[field];
  if (!Array.isArray(value)) return null;
  return (
    <p id={id} className={className}>
      {(value as string[]).join(' ')}
    </p>
  );
}

/**
 * The shared `non_field_errors` + `detail` footer every bulletin/table form shows.
 *
 * A form that names its `shownFields` (the ones it renders a `FieldError` for) also gets
 * here a refusal about any other field, which would otherwise show nowhere (#5764).
 */
export function FormErrors({
  errors,
  shownFields,
  className = 'text-sm text-destructive',
}: {
  errors: BulletinFieldErrors;
  shownFields?: string[];
  className?: string;
}) {
  const elsewhere = shownFields
    ? Object.keys(errors).filter(
        (field) => !['non_field_errors', 'detail', ...shownFields].includes(field)
      )
    : [];
  return (
    <>
      {Array.isArray(errors.non_field_errors) && (
        <p className={className}>{errors.non_field_errors.join(' ')}</p>
      )}
      {typeof errors.detail === 'string' && <p className={className}>{errors.detail}</p>}
      {elsewhere.map((field) => (
        <FieldError key={field} errors={errors} field={field} className={className} />
      ))}
    </>
  );
}
