import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import type { FieldProps } from '@/rituals/types';

export function TextAreaField({ field, value, onChange, disabled }: FieldProps) {
  return (
    <div className="space-y-2">
      <Label htmlFor={field.name}>{field.label}</Label>
      <Textarea
        id={field.name}
        value={value ?? ''}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
      />
      {field.help && <p className="text-xs text-muted-foreground">{field.help}</p>}
    </div>
  );
}
