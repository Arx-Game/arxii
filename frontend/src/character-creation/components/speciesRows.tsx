/** What the Origin and Heritage steps share about species (#6210): parents only. */
import { Field } from '../folio';

/** One labelled line of names on a closed row. */
export function NamesProfile({ label, names }: { label: string; names: string[] }) {
  return (
    <>
      <span className="profile-key">{label}</span>
      <span>{names.join(', ')}</span>
    </>
  );
}

/** The species filter above a list. The page keeps the pick, so both steps read one. */
export function SpeciesFilter({
  names,
  value,
  onChange,
}: {
  names: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Field id="species_filter" label="Species">
      <select id="species_filter" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Any</option>
        {names.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
    </Field>
  );
}
