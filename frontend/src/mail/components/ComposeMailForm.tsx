import { useEffect, useState } from 'react';
import { useSendMail } from '../queries';
import type { PlayerMail } from '../types';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { SubmitButton } from '@/components/SubmitButton';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import TenureSearch from '@/components/TenureSearch';
import MyTenureSelect from '@/components/MyTenureSelect';
import {
  EMPTY_DRAFT,
  readStoredDraft,
  replaceDraft,
  useDraftStore,
  writeStoredDraft,
  type DraftKey,
} from '@/game/useDraftStore';
import { selectBrowsingEntryId } from '@/store/gameSlice';
import { useAppSelector } from '@/store/hooks';

interface Props {
  replyTo?: PlayerMail | null;
  onSent?: () => void;
  /**
   * Pre-fill props for a "compose to a specific character" quick action
   * (#2160's character-card "Message the player"). When
   * `initialRecipientTenureId` is set, the recipient row renders a static
   * "To: {initialRecipientDisplay}" label instead of `TenureSearch` - that
   * component's display text is internal state we can't hand it from outside.
   */
  initialRecipientTenureId?: number;
  initialRecipientDisplay?: string;
  /**
   * When set, hides `MyTenureSelect` and sends from this tenure — only pass
   * this when the sender is unambiguous (a single active tenure resolvable
   * from context); otherwise omit it and let the player pick among theirs.
   */
  fixedSenderTenureId?: number;
}

/** Nothing is kept there: no text and no address. */
function isEmptyAt(key: DraftKey): boolean {
  const stored = readStoredDraft(key);
  return !stored.subject && !stored.content && !stored.addressed;
}

/**
 * An unsent letter is kept in the store that keeps unsent poses, until it is sent or the
 * player empties it. It belongs to the character who writes: the sender once one is
 * chosen, and the character being played until then. A reply is kept under the letter it
 * answers, which was addressed to one character.
 */
export function ComposeMailForm(props: Props) {
  // Another character gets a form of their own.
  const entryId = useAppSelector(selectBrowsingEntryId) ?? 0;
  return <LetterForm key={entryId} entryId={entryId} {...props} />;
}

function LetterForm({
  entryId,
  replyTo,
  onSent,
  initialRecipientTenureId,
  initialRecipientDisplay,
  fixedSenderTenureId,
}: Props & { entryId: number }) {
  const accountId = useAppSelector((state) => state.auth?.account?.id) ?? 0;
  const addressedKey: DraftKey = {
    accountId,
    personaId: entryId,
    conversationKey: `mail:addressed:${initialRecipientTenureId ?? 'any'}`,
  };
  const [addressed] = useState(() => readStoredDraft(addressedKey).addressed);
  const [recipient, setRecipient] = useState<number | null>(
    initialRecipientTenureId ?? addressed?.recipient ?? null
  );
  const [recipientName, setRecipientName] = useState(addressed?.display ?? '');
  const [senderTenure, setSenderTenure] = useState<number | null>(
    fixedSenderTenureId ?? addressed?.sender ?? null
  );
  const sendMail = useSendMail();
  const queryClient = useQueryClient();

  const letterKey = (to: number | null, from: number | null): DraftKey => {
    if (replyTo) {
      return { accountId, personaId: 0, conversationKey: `mail:reply:${replyTo.id}` };
    }
    return from == null
      ? { accountId, personaId: entryId, conversationKey: `mail:to:${to ?? 'nobody'}` }
      : { accountId, personaId: 0, conversationKey: `mail:from:${from}:to:${to ?? 'nobody'}` };
  };
  const openKey = letterKey(recipient, senderTenure);
  const { draft, update } = useDraftStore(openKey);

  let prefill = { subject: '', message: '' };
  if (replyTo) {
    const quoted = replyTo.message
      .split('\n')
      .map((line) => `> ${line}`)
      .join('\n');
    prefill = {
      subject: replyTo.subject.startsWith('Re:') ? replyTo.subject : `Re: ${replyTo.subject}`,
      message: `\n\n${quoted}`,
    };
  }
  const subject = draft.subject ?? prefill.subject;
  const message = draft.subject === undefined ? prefill.message : draft.content;

  useEffect(() => {
    if (replyTo) {
      setRecipient(replyTo.sender_tenure);
      setSenderTenure(replyTo.recipient_tenure);
    }
  }, [replyTo]);

  // Syncs the pre-filled recipient/sender when a parent hands us a new one
  // (e.g. the character-card "Message the player" dialog is reused for a
  // different character without remounting this form).
  useEffect(() => {
    if (initialRecipientTenureId != null) {
      setRecipient(initialRecipientTenureId);
    }
  }, [initialRecipientTenureId]);

  useEffect(() => {
    if (fixedSenderTenureId != null) {
      setSenderTenure(fixedSenderTenureId);
    }
  }, [fixedSenderTenureId]);

  /** The player picks a recipient or a sender. */
  const address = (to: number | null, name: string, from: number | null) => {
    // What was written before somebody was chosen goes along to the choice, unless a letter
    // waits there already. A letter to somebody stays theirs when another is chosen.
    const fillsAnEmptyPlace =
      (recipient == null || to === recipient) && (senderTenure == null || from === senderTenure);
    const next = letterKey(to, from);
    const waiting = readStoredDraft(next);
    if (!replyTo && fillsAnEmptyPlace && (draft.subject || draft.content)) {
      if (!waiting.subject && !waiting.content) {
        writeStoredDraft(next, draft);
        writeStoredDraft(openKey, EMPTY_DRAFT);
      }
    }
    if (!replyTo) {
      writeStoredDraft(addressedKey, {
        ...EMPTY_DRAFT,
        addressed: { recipient: to, display: name, sender: from },
      });
    }
    setRecipient(to);
    setRecipientName(name);
    setSenderTenure(from);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!recipient || !senderTenure) return;
    // Put away as it is sent, so a form that opens before the answer is empty and nobody sends
    // it twice. A refused letter comes back, unless another has been begun there meanwhile.
    const sent = replyTo ? [openKey] : [openKey, addressedKey];
    const kept = [draft, readStoredDraft(addressedKey)];
    sent.forEach((key) => writeStoredDraft(key, EMPTY_DRAFT));
    // Not `mutate` callbacks: those are dropped when the form closes while the letter is on
    // its way.
    sendMail
      .mutateAsync({
        recipient_tenure: recipient,
        sender_tenure: senderTenure,
        subject,
        message,
        in_reply_to: replyTo?.id,
      })
      .then(() => {
        queryClient.invalidateQueries({ queryKey: ['mail'] });
        // The player may have turned to another letter since: only a form that still shows the
        // sent one is emptied.
        if (isEmptyAt(openKey)) replaceDraft(openKey, EMPTY_DRAFT);
        // The letter that waited while a reply was written comes back. Without one, restore
        // to the fixed pre-fill (if any) rather than blanking it: a reused mounted form
        // (dialog stays mounted while closed, see JournalComposerDialog) must stay valid to
        // send again.
        const waiting = readStoredDraft(addressedKey).addressed;
        setRecipient(initialRecipientTenureId ?? waiting?.recipient ?? null);
        setRecipientName(waiting?.display ?? '');
        setSenderTenure(fixedSenderTenureId ?? waiting?.sender ?? null);
        onSent?.();
      })
      .catch((err: Error) => {
        sent.forEach((key, i) => isEmptyAt(key) && replaceDraft(key, kept[i]));
        toast.error(err.message);
      });
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-2">
      <div className="flex gap-2">
        {initialRecipientTenureId != null ? (
          <div className="flex w-64 flex-col justify-end pb-1">
            <span className="text-sm font-medium">To: {initialRecipientDisplay}</span>
          </div>
        ) : (
          <TenureSearch
            key={replyTo?.id ?? 'new'}
            value={recipient}
            initialDisplay={replyTo ? '' : recipientName}
            onChange={(id, name) => address(id, name ?? '', senderTenure)}
          />
        )}
        {fixedSenderTenureId == null && (
          <MyTenureSelect
            value={senderTenure}
            onChange={(id) => address(recipient, recipientName, id)}
          />
        )}
      </div>
      <Input
        placeholder="Subject"
        value={subject}
        readOnly={sendMail.isPending}
        onChange={(e) => update({ subject: e.target.value, content: message })}
      />
      <Textarea
        placeholder="Message (Markdown supported)"
        value={message}
        readOnly={sendMail.isPending}
        onChange={(e) => update({ subject, content: e.target.value })}
      />
      <SubmitButton disabled={!recipient || !senderTenure} isLoading={sendMail.isPending}>
        Send
      </SubmitButton>
    </form>
  );
}

export default ComposeMailForm;
