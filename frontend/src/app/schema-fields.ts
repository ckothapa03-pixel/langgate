// Turns a JSON Schema into a flat list of inputs, and the inputs back into an object.
import { FieldSchema, FieldValue, HitlRequest } from './api.service';

export type Kind = 'select' | 'boolean' | 'number' | 'date' | 'list' | 'json' | 'text';

export interface Field {
  key: string; // dotted, for example contact.email
  path: string[];
  label: string;
  kind: Kind;
  options: string[];
}

export function fieldsOf(schema: HitlRequest['args_json_schema']): Field[] {
  const resolve = (s: FieldSchema): FieldSchema => {
    if (s.$ref) return resolve(schema.$defs?.[s.$ref.split('/').pop()!] ?? {});
    const choice = s.anyOf?.find((option) => option.type !== 'null');
    return choice ? { ...resolve(choice), title: s.title } : s;
  };
  const walk = (properties: Record<string, FieldSchema>, path: string[], names: string[]): Field[] =>
    Object.entries(properties).flatMap(([name, raw]) => {
      const s = resolve(raw);
      const at = [...path, name];
      const titles = [...names, raw.title ?? name];
      if (s.properties) return walk(s.properties, at, titles);
      let kind: Kind = 'text';
      if (s.enum) kind = 'select';
      else if (s.type === 'boolean') kind = 'boolean';
      else if (s.type === 'number' || s.type === 'integer') kind = 'number';
      else if (s.format === 'date') kind = 'date';
      else if (s.type === 'array') kind = resolve(s.items ?? {}).type === 'string' ? 'list' : 'json';
      else if (s.type === 'object') kind = 'json';
      return [{ key: at.join('.'), path: at, label: titles.join(' / ').replace(/\bId\b/g, 'ID'), kind, options: s.enum ?? [] }];
    });
  return walk(schema.properties, [], []);
}

export function read(args: Record<string, unknown>, field: Field): unknown {
  return field.path.reduce<unknown>((value, part) => (value as Record<string, unknown>)?.[part], args);
}

export function toControl(value: unknown, kind: Kind): FieldValue {
  if (kind === 'list') return ((value as string[]) ?? []).join(', ');
  if (kind === 'json') return JSON.stringify(value);
  return value as FieldValue;
}

export function fromControl(value: FieldValue, kind: Kind): unknown {
  if (kind === 'list') {
    return String(value ?? '')
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
  }
  if (kind !== 'json') return value;
  try {
    return JSON.parse(String(value));
  } catch {
    return value; // the server rejects it with a field error
  }
}

export function assemble(fields: Field[], values: Record<string, FieldValue>) {
  const result: Record<string, unknown> = {};
  for (const field of fields) {
    let node = result;
    for (const part of field.path.slice(0, -1)) {
      node = (node[part] ??= {}) as Record<string, unknown>;
    }
    node[field.path[field.path.length - 1]] = fromControl(values[field.key], field.kind);
  }
  return result;
}
