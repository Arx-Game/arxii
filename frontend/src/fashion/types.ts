import type { components } from '@/generated/api';

/**
 * Fashion presentation + peer-judging types (#514, Outfits Phase C).
 *
 * The read shape (``FashionPresentation``) carries ``presenter_name``, the face
 * that presented, and ``presenter``, a CharacterSheet pk that is null unless the
 * viewer may link that face to it (#5403). The panel compares the pk with the
 * active roster entry to mark "(You)" and to hide the Judge action on that row.
 */
export type FashionPresentation = components['schemas']['FashionPresentation'];
export type PresentationPayload = components['schemas']['FashionPresentationRequest'];
export type FashionReview = components['schemas']['FashionReview'];
export type FashionNomination = components['schemas']['FashionNomination'];
export type JudgementPayload = components['schemas']['FashionJudgementRequest'];
