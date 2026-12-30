/** What a mission shows in place of its step while the fight it started is running. */
export function MissionPaused() {
  return (
    <p className="p-3 text-sm text-muted-foreground" data-testid="mission-paused">
      A fight is underway. The mission continues when it ends.
    </p>
  );
}
