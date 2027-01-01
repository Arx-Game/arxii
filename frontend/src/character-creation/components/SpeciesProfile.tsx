/** The species an origin or a beginning allows, on its closed row (#6210): parents only. */
export function SpeciesProfile({ names }: { names: string[] }) {
  return (
    <>
      <span className="profile-key">Species</span>
      <span>{names.join(', ')}</span>
    </>
  );
}
