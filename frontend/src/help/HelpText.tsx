/**
 * A help text drawn as plain paragraphs (#5346).
 *
 * The text is staff-written and shown to every player, so it is only ever rendered as
 * text nodes: blank lines split paragraphs, a single line break stays a line break, and
 * nothing in it is treated as markup.
 */
export function HelpText({ text }: { text: string }) {
  const paragraphs = text
    .split(/\n\s*\n/)
    .map((paragraph) => paragraph.trim())
    .filter(Boolean);
  // A key from the words themselves, numbered only where a paragraph repeats.
  const seen = new Map<string, number>();
  return (
    <>
      {paragraphs.map((paragraph) => {
        const count = (seen.get(paragraph) ?? 0) + 1;
        seen.set(paragraph, count);
        return (
          <p key={`${count}:${paragraph}`} className="help-text">
            {paragraph}
          </p>
        );
      })}
    </>
  );
}
