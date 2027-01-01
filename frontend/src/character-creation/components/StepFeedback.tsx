import { useState } from 'react';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { submitFeedback } from '@/submissions/api';
import { DescriptionForm } from '@/submissions/SubmissionForm';
import { STAGE_LABELS, type CGExplanations, type Stage } from '../types';

interface StepFeedbackProps {
  stage: Stage;
  copy: CGExplanations | undefined;
}

/**
 * The Feedback button at the foot of every step (#6180). Its label is the creation wording
 * row `feedback_link`; staff blank that row to take the button away.
 */
export function StepFeedback({ stage, copy }: StepFeedbackProps) {
  const [open, setOpen] = useState(false);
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
            submit={(description) => submitFeedback({ description, creation_stage: stage })}
            onSent={() => {
              setOpen(false);
              toast.success('Thanks for your feedback. Staff will review it.');
            }}
          />
        </DialogContent>
      </Dialog>
    </div>
  );
}
