/**
 * `?character_sheet=<id>`: the character a request is ABOUT (the character sheet page can show
 * another of the player's characters than the one this tab plays). The character the tab
 * plays is never named by the request: `apiFetch` sends it as the `X-Character-ID` header.
 */
export function aboutSheet(url: string, characterSheetId: number): string {
  return `${url}${url.includes('?') ? '&' : '?'}character_sheet=${characterSheetId}`;
}
