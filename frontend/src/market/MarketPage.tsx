/**
 * Market center (#2066): browse capital squares, buy stock and unfinished
 * wares, finish purchases with your own prose, and find crafters' shops.
 *
 * Two-tier geography (design tenet): goods buy remotely or in person; the
 * shop directory only *advertises* services — using one means visiting the
 * crafter's shop on the grid.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { toast } from 'sonner';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import {
  dispatchMarketAction,
  finishingPassesQuery,
  getFinishingPasses,
  getMarketSquares,
  getServiceOffers,
  type FinishingPass,
  type MarketSquare,
  type ServiceOffer,
  type WareListing,
} from './api';
import { CommissionDialog } from './CommissionDialog';

export function MarketPage() {
  const { entry: activeEntry, name: myName } = useBrowsingIdentity();
  const characterId = activeEntry?.character_id ?? undefined;
  const [commissioning, setCommissioning] = useState<ServiceOffer | null>(null);
  const [naming, setNaming] = useState<FinishingPass | null>(null);

  const { data: squares = [], isLoading } = useQuery({
    queryKey: ['market-squares'],
    queryFn: getMarketSquares,
  });
  const { data: offers = [] } = useQuery({
    queryKey: ['market-service-offers'],
    queryFn: getServiceOffers,
  });

  return (
    <div className="mx-auto max-w-5xl space-y-8 p-6">
      <div>
        <h1 className="theme-heading text-3xl font-bold">The Markets</h1>
        <p className="mt-2 text-muted-foreground">
          Materials and ready wares trade in the squares. Unfinished pieces are yours to name and
          describe. For custom work, commission a crafter at their shop.
        </p>
      </div>

      {isLoading && <div className="h-24 animate-pulse rounded bg-muted" />}
      {characterId != null && (
        <UnnamedPieces characterId={characterId} naming={naming} onNaming={setNaming} />
      )}
      {squares.map((square) => (
        <SquareSection
          key={square.id}
          square={square}
          characterId={characterId}
          onNaming={setNaming}
        />
      ))}

      <Card>
        <CardHeader>
          <CardTitle>Crafters&apos; Shops</CardTitle>
        </CardHeader>
        <CardContent>
          {offers.length === 0 ? (
            <p className="text-sm text-muted-foreground">No standing service offers yet.</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {offers.map((offer) => (
                <li key={offer.id} className="flex items-baseline justify-between">
                  <span>
                    <span className="font-medium">{offer.crafter_name}</span> -{' '}
                    {offer.recipe_kind.replace('_', ' ')}
                  </span>
                  <span className="flex items-center gap-2 text-muted-foreground">
                    {offer.fee}c
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!characterId}
                      onClick={() => setCommissioning(offer)}
                    >
                      Commission
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-muted-foreground">
            A commission runs in the crafter&apos;s shop: you must be standing there to commission.
          </p>
        </CardContent>
      </Card>

      {commissioning && characterId != null && (
        <CommissionDialog
          open
          onOpenChange={(next) => !next && setCommissioning(null)}
          offer={commissioning}
          characterId={characterId}
          myName={myName ?? 'You'}
        />
      )}
    </div>
  );
}

interface SquareSectionProps {
  square: MarketSquare;
  characterId: number | undefined;
  /** Opens the form that names a piece just bought. */
  onNaming: (piece: FinishingPass) => void;
}

function SquareSection({ square, characterId, onNaming }: SquareSectionProps) {
  const queryClient = useQueryClient();
  const buy = useMutation({
    mutationFn: ({
      key,
      kwargs,
    }: {
      key: 'market_buy_stock' | 'market_buy_ware';
      kwargs: Record<string, unknown>;
    }) => dispatchMarketAction(characterId!, key, kwargs),
    onSuccess: async (message, { key, kwargs }) => {
      void queryClient.invalidateQueries({ queryKey: ['market-squares'] });
      void queryClient.invalidateQueries({ queryKey: ['inventory'] });
      void queryClient.invalidateQueries({ queryKey: ['status', 'purse'] });
      if (key === 'market_buy_ware') {
        void queryClient.invalidateQueries({
          queryKey: finishingPassesQuery(characterId).queryKey,
        });
        // The form that opens is the answer; the message gives the telnet line for it. The
        // piece is bought whether or not this load succeeds, so a failure is not the sale's.
        const [bought] = await getFinishingPasses(kwargs.listing_id as number).catch(() => []);
        if (bought) return onNaming(bought);
      }
      toast.success(message);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>{square.name}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-6">
        {square.stalls.map((stall) => (
          <div key={stall.id}>
            <h3 className="mb-2 font-semibold">
              {stall.name}
              {stall.owner_name && (
                <span className="ml-2 text-sm font-normal text-muted-foreground">
                  {stall.owner_name}&apos;s stall
                </span>
              )}
            </h3>
            <ul className="space-y-2 text-sm">
              {stall.stock_listings.map((stock) => (
                <li key={`s${stock.id}`} className="flex items-center justify-between">
                  <span>{stock.template_name}</span>
                  <span className="flex items-center gap-2">
                    <span className="text-muted-foreground">{stock.price}c</span>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!characterId || buy.isPending}
                      onClick={() =>
                        buy.mutate({ key: 'market_buy_stock', kwargs: { listing_id: stock.id } })
                      }
                    >
                      Buy
                    </Button>
                  </span>
                </li>
              ))}
              {stall.ware_listings.map((ware) => (
                <WareRow
                  key={`w${ware.id}`}
                  ware={ware}
                  disabled={!characterId || buy.isPending}
                  onBuy={() =>
                    buy.mutate({ key: 'market_buy_ware', kwargs: { listing_id: ware.id } })
                  }
                />
              ))}
              {stall.stock_listings.length === 0 && stall.ware_listings.length === 0 && (
                <li className="text-muted-foreground">Nothing on the shelves.</li>
              )}
            </ul>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

interface WareRowProps {
  ware: WareListing;
  disabled: boolean;
  onBuy: () => void;
}

function WareRow({ ware, disabled, onBuy }: WareRowProps) {
  return (
    <li className="flex items-center justify-between">
      <span>
        {ware.item_name}
        <Badge variant="outline" className="ml-2">
          unfinished: you describe it
        </Badge>
        <span className="ml-2 text-xs text-muted-foreground">by {ware.seller_name}</span>
      </span>
      <span className="flex items-center gap-2">
        <span className="text-muted-foreground">{ware.price}c</span>
        <Button size="sm" variant="outline" disabled={disabled} onClick={onBuy}>
          Buy
        </Button>
      </span>
    </li>
  );
}

interface UnnamedPiecesProps {
  characterId: number;
  /** The piece whose form is open. */
  naming: FinishingPass | null;
  onNaming: (piece: FinishingPass | null) => void;
}

/** The pieces the player has bought and not named, and the form that names one (#5757). */
function UnnamedPieces({ characterId, naming, onNaming }: UnnamedPiecesProps) {
  const { data: pieces = [] } = useQuery(finishingPassesQuery(characterId));

  return (
    <>
      {pieces.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Waiting for a name</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2 text-sm">
              {pieces.map((piece) => (
                <li key={piece.id} className="flex items-center justify-between">
                  <span>{piece.item_name}</span>
                  <Button size="sm" variant="outline" onClick={() => onNaming(piece)}>
                    Name it
                  </Button>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
      <Dialog open={naming !== null} onOpenChange={(open) => !open && onNaming(null)}>
        {naming && (
          <DialogContent aria-describedby={undefined}>
            <DialogHeader>
              <DialogTitle>{naming.item_name}</DialogTitle>
            </DialogHeader>
            <FinishWareForm
              key={naming.id}
              characterId={characterId}
              finishingPassId={naming.id}
              onFinished={() => onNaming(null)}
            />
          </DialogContent>
        )}
      </Dialog>
    </>
  );
}

/**
 * FinishWareForm — name and describe a purchased ware (the prose is yours).
 * Opened by the purchase, and from the pieces that wait for a name (#5757).
 */
function FinishWareForm({
  characterId,
  finishingPassId,
  onFinished,
}: {
  characterId: number;
  finishingPassId: number;
  onFinished: () => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const finish = useMutation({
    mutationFn: () =>
      dispatchMarketAction(characterId, 'market_finish_ware', {
        finishing_pass_id: finishingPassId,
        name,
        description,
      }),
    onSuccess: (message) => {
      toast.success(message);
      void queryClient.invalidateQueries({ queryKey: finishingPassesQuery(characterId).queryKey });
      void queryClient.invalidateQueries({ queryKey: ['inventory'] });
      onFinished();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="space-y-2">
      <Label htmlFor="finish-name">Name</Label>
      <Input
        id="finish-name"
        maxLength={255}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <Label htmlFor="finish-description">Description</Label>
      <Textarea
        placeholder="Describe it in your own words; this prose is yours."
        value={description}
        onChange={(event) => setDescription(event.target.value)}
        id="finish-description"
      />
      <Button
        size="sm"
        disabled={finish.isPending || (!name.trim() && !description.trim())}
        onClick={() => finish.mutate()}
      >
        Finish
      </Button>
    </div>
  );
}
