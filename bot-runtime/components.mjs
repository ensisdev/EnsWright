export function componentText(component) {
  if (component == null) return '';
  if (typeof component === 'string') {
    if (component.startsWith('{') || component.startsWith('[') || component.startsWith('"')) { try { return componentText(JSON.parse(component)); } catch {} }
    return component;
  }
  if (Array.isArray(component)) return component.map(componentText).join('');
  if (component.type && 'value' in component) return componentText(component.value);
  return componentText(component.text || component.translate || '') + componentText(component.extra || []);
}
