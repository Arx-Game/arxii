import { useState } from 'react';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { submitFeedback } from '@/submissions/api';
import { DescriptionForm } from '@/submissions/SubmissionForm';
import { STAGE_LABELS, type CGExplanations, type Stage } from '../types';
import { useKeptState } from '../useKeptState';

interface StepFeedbackProps {
  draftId: number;
  stage: Stage;
  copy: CGExplanations | undefined;
}

/**
 * The Feedback button at the foot of every step (#6180). Its label is the creation wording
 * row `feedback_link`; staff blank that row to take the button away. What is typed is kept until
 * it is sent, so the box can be closed to look at the step again.
 */
export function StepFeedback({ draftId, stage, copy }: StepFeedbackProps) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useKeptState(`${draftId}:feedback:${stage}`, '');
  const label = copy && (copy.feedback_link ?? 'Feedback').trim();
  if (!label) return null;
  return (
    // React sends a dialog's blur up through its parents, and the page saves the step on blur.
    <div className="step-feedback" onBlur={(event) => event.stopPropagation()}>
      <button type="button" onClick={() => setOpen(true)}>
        {label}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="rounded-none" aria-describedby={undefined}>
          <DialogHeader>
            <DialogTitle className="theme-heading">
              {label}: {STAGE_LABELS[stage]}
            </DialogTitle>
          </DialogHeader>
          <DescriptionForm
            label={label}
            text={text}
            onTextChange={setText}
            submit={(description) => submitFeedback({ description, creation_stage: stage })}
            onSent={() => {
              setText('');
              setOpen(false);
              toast.success('Thanks for your feedback. Staff will review it.');
            }}
          />
        </DialogContent>
      </Dialog>
    </div>
  );
}
