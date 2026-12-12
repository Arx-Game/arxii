// Keep the server-validated JSON form usable even if the editor cannot load.
document.addEventListener('DOMContentLoaded', () => {
  const source = document.querySelector('#id_draft');
  const key = document.querySelector('#id_key');
  if (!source || !key || source.disabled) return;
  let draft;
  try {
    draft = JSON.parse(source.value || 'null') || {
      key: key.value, family: '', label: '', low: 0, high: 10, start: 5, two_way: true,
      lower_label: '', upper_label: '', rules: [],
    };
  } catch {
    return;
  }
  if (!Array.isArray(draft.rules)) return;
  const root = document.createElement('div');
  source.before(root);
  const save = () => {
    draft.key = key.value;
    source.value = JSON.stringify(draft);
  };
  key.addEventListener('input', save);
  const button = (title, action) => {
    const element = document.createElement('button');
    element.type = 'button';
    element.className = 'button';
    element.textContent = title;
    element.addEventListener('click', () => { action(); save(); render(); });
    return element;
  };
  function group(title, row, defaults, open) {
    const block = document.createElement('details');
    block.open = open;
    const summary = document.createElement('summary');
    summary.textContent = title;
    block.append(summary);
    for (const [name, fallback] of Object.entries(defaults)) {
      const label = document.createElement('label');
      label.style.cssText = 'float:none;display:inline-grid;margin:6px;width:15rem;gap:4px';
      label.textContent = name.replaceAll('_', ' ');
      const input = document.createElement('input');
      const value = row[name] ?? fallback;
      input.type = typeof fallback === 'boolean' ? 'checkbox' : typeof fallback === 'number' ? 'number' : 'text';
      input.checked = value === true;
      input.value = Array.isArray(value) ? value.join(', ') : value;
      input.addEventListener('input', () => {
        if (input.type === 'checkbox') row[name] = input.checked;
        else if (input.type === 'number') row[name] = Number(input.value);
        else if (name === 'effects') row[name] = input.value.split(',').map(x => x.trim()).filter(Boolean);
        else if (!input.value && ['reset','threshold'].includes(name)) row[name] = null;
        else row[name] = input.value;
        save();
      });
      label.append(input);
      block.append(label);
    }
    root.append(block);
    return block;
  }
  function render() {
    root.replaceChildren();
    group('Range and timing', draft, {label:'',family:'',low:'',high:'',start:'',two_way:true,
      lower_label:'',upper_label:'',duration_seconds:0,duration_rounds:0,tick_rounds:0,tick_seconds:0}, true);
    const guidance = document.createElement('p');
    guidance.textContent = 'Use cross for milestones and lower, upper or expire for outcomes. Separate effects with commas. Enter flow:Name to run a saved flow. Save and continue editing to preview.';
    root.append(guidance);
    draft.rules.forEach((rule, index) => {
      const block = group([index + 1, rule.event, rule.role, rule.when !== 'True' && rule.when].filter(Boolean).join(' · '),
        rule, {event:'',role:'',when:'True',delta:'0',effects:[],threshold:'',direction:'both',
          reset:'',priority:0,once:false,close:false,carry:false,seconds:0,rounds:0,poses:0,
          clock:'',shared:false,cost:'0',difficulty:'0'}, !rule.event);
      block.append(button('Remove rule', () => draft.rules.splice(index, 1)));
    });
    root.append(button('Add rule', () => draft.rules.push({event:''})));
  }
  render();
  source.hidden = true;
});
