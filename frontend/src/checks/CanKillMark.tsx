/** The mark on a result that can kill the character; one look on the card, line and wheel. */
export function CanKillMark() {
  return (
    <span className="whitespace-nowrap rounded border border-red-600 px-1.5 text-[11.5px] font-semibold text-red-700 dark:border-red-700 dark:text-red-300">
      Can kill
    </span>
  );
}
