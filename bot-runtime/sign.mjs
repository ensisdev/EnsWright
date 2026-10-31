// Emulates how a client renders sign components before echoing them in update_sign.
// A real client substitutes its own language entries; missing keys fall back to `fallback`, then the raw key.

export function simplifyNbt(tag) {
  if (tag == null || typeof tag !== 'object') return tag;
  if (tag.type === 'compound') return Object.fromEntries(Object.entries(tag.value).map(([k, v]) => [k, simplifyNbt(v)]));
  if (tag.type === 'list') return (tag.value?.value || []).map(value => simplifyNbt({type: tag.value.type, value}));
  if ('type' in tag && 'value' in tag) return tag.value;
  return tag;
}

function parse(component) {
  if (typeof component !== 'string') return component;
  const trimmed = component.trim();
  if (trimmed.startsWith('{') || trimmed.startsWith('[') || trimmed.startsWith('"')) {
    try { return JSON.parse(trimmed); } catch { return component; }
  }
  return component;
}

export function renderComponent(component, translations = {}) {
  const value = parse(component);
  if (value == null) return '';
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.map(part => renderComponent(part, translations)).join('');
  let text = '';
  if (typeof value.translate === 'string') {
    const own = Object.prototype.hasOwnProperty.call(translations, value.translate) ? translations[value.translate] : undefined;
    text = own ?? value.fallback ?? value.translate;
  } else if (value.text != null) text = String(value.text);
  return text + renderComponent(value.extra || [], translations);
}

export function signLines(blockEntity, translations = {}, front = true) {
  const side = blockEntity?.[front ? 'front_text' : 'back_text'];
  const messages = Array.isArray(side?.messages) ? side.messages : [];
  return [0, 1, 2, 3].map(i => renderComponent(messages[i] ?? '', translations));
}

export const positionKey = location => `${location.x},${location.y},${location.z}`;
