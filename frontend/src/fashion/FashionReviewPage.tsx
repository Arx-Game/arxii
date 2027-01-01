/**
 * The yearly Fashion Review (#6166): nominate an outfit of your own, vote for one, and read which
 * outfits gained acclaim last time. Every rule is the server's; this page shows its answers.
 */

import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { COPPERS_PER_GOLD, formatCoppers } from '@/lib/currency';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import { useFashionReviewAction, useFashionReviewQuery } from './queries';
import type { FashionNomination, FashionReview } from './types';

export function FashionReviewPage() {
  const { entry } = useBrowsingIdentity();
  const characterId = entry?.character_id ?? undefined;
  const { data: review, isError } = useFashionReviewQuery(characterId);

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <h1 className="theme-heading text-3xl font-bold">The Fashion Review</h1>
      {isError && <p role="alert">The Fashion Review could not be loaded.</p>}
      {review && characterId !== undefined && (
        <>
          <div className="space-y-1">
            {review.summary && <p>{review.summary}</p>}
            {!review.is_here && review.nominations_open && (
              <p className="text-muted-foreground">
                Nominations and votes are written at the Whisper House.
              </p>
            )}
          </div>
          <Nominate review={review} characterId={characterId} />
          <Nominations review={review} characterId={characterId} />
          <Acclaimed review={review} />
        </>
      )}
    </div>
  );
}

interface PartProps {
  review: FashionReview;
  characterId: number;
}

function Nominate({ review, characterId }: PartProps) {
  const nominate = useFashionReviewAction(characterId, 'nominate_outfit');
  if (review.outfits_to_nominate.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Your outfits</CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="space-y-2">
          {review.outfits_to_nominate.map((outfit) => (
            <li key={outfit.id} className="flex items-center justify-between gap-4">
              <span>{outfit.name}</span>
              <Button
                size="sm"
                aria-label={`Nominate ${outfit.name} for ${review.fee}g`}
                disabled={!review.is_here || nominate.isPending}
                onClick={() => nominate.mutate({ outfit_id: outfit.id })}
              >
                Nominate for {review.fee}g
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

function Nominations({ review, characterId }: PartProps) {
  const [picked, setPicked] = useState('');
  const [donation, setDonation] = useState('');
  const vote = useFashionReviewAction(characterId, 'vote_fashion_review');
  if (!review.nominations_open) return null;
  const voting = review.voting_open && review.is_here && review.own_vote === null;
  const gold = Number(donation || 0);
  const isWhole = Number.isInteger(gold) && gold >= 0;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Nominated in {review.year}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {review.nominations.length === 0 && <p>No outfits yet.</p>}
        {voting ? (
          <RadioGroup value={picked} onValueChange={setPicked} aria-label="Your vote">
            {review.nominations.map((row) => (
              <div key={row.id} className="flex items-center gap-2">
                <RadioGroupItem value={String(row.id)} id={`nomination-${row.id}`} />
                <Label htmlFor={`nomination-${row.id}`} className="text-base font-normal">
                  <OutfitLine row={row} />
                </Label>
              </div>
            ))}
          </RadioGroup>
        ) : (
          <ul className="space-y-2">
            {review.nominations.map((row) => (
              <li key={row.id}>
                <OutfitLine row={row} />
                {review.own_vote?.nomination === row.id && (
                  <span className="ml-2 text-sm text-muted-foreground">
                    Your vote gives {review.own_vote.acclaim} acclaim
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        {voting && review.nominations.length > 0 && (
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              vote.mutate({ nomination_id: Number(picked), donation: gold * COPPERS_PER_GOLD });
            }}
          >
            <div className="space-y-1">
              <Label htmlFor="review-donation">Donation in gold</Label>
              <Input
                id="review-donation"
                type="number"
                min={0}
                step={1}
                className="w-40"
                value={donation}
                onChange={(event) => setDonation(event.target.value)}
              />
            </div>
            <Button type="submit" disabled={picked === '' || !isWhole || vote.isPending}>
              Vote for {formatCoppers((review.fee + (isWhole ? gold : 0)) * COPPERS_PER_GOLD)}
            </Button>
            <p className="w-full text-sm text-muted-foreground">
              Every 500g given to the Whisper House makes your vote more likely to count.
            </p>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

function Acclaimed({ review }: { review: FashionReview }) {
  if (review.last_year === null) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Acclaimed in {review.last_year}</CardTitle>
      </CardHeader>
      <CardContent>
        {review.acclaimed.length === 0 && <p>No outfits.</p>}
        <ol className="space-y-2">
          {review.acclaimed.map((row) => (
            <li key={row.id} className="flex justify-between gap-4">
              <OutfitLine row={row} />
              <span>+{row.acclaim_gained} acclaim</span>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}

/** An outfit and the face that nominated it, which is gone when that face was removed. */
function OutfitLine({ row }: { row: FashionNomination }) {
  return (
    <span>
      <span className="font-medium">{row.outfit_name}</span>
      {row.nominated_by && (
        <span className="text-muted-foreground"> nominated by {row.nominated_by}</span>
      )}
    </span>
  );
}
