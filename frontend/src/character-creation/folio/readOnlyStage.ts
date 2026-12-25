import { createContext, useContext } from 'react';

/**
 * Whether staff are reviewing the character, so the stage takes no input (#5773). The page
 * turns off every control itself; this is for the few saves a stage makes by itself when it
 * opens (the suggested life, a question's only group, a gift or technique no longer offered).
 */
export const ReadOnlyStageContext = createContext(false);

export function useReadOnlyStage(): boolean {
  return useContext(ReadOnlyStageContext);
}
