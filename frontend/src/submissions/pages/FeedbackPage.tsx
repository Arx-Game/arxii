import { submitFeedback } from '@/submissions/api';
import { SubmissionForm } from '@/submissions/SubmissionForm';

export function FeedbackPage() {
  return (
    <SubmissionForm
      title="Send Feedback"
      intro="Staff read all feedback."
      placeholder="What's on your mind?"
      successMessage="Thanks for your feedback. Staff will review it."
      submitWithoutCharacter={(description) => submitFeedback({ description })}
      submitFn={submitFeedback}
    />
  );
}
