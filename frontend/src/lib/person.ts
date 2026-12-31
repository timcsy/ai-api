export interface Named {
  email: string;
  display_name?: string | null;
}

export const nameOf = (p: Named) => p.display_name?.trim() || p.email;

/** One line, for lists, menus and confirmations. */
export const fullName = (p: Named) => (nameOf(p) === p.email ? p.email : `${nameOf(p)}（${p.email}）`);

export const byName = (a: Named, b: Named) => nameOf(a).localeCompare(nameOf(b), "zh-TW");

export const matchesPerson = (p: Named, term: string) =>
  `${p.email} ${p.display_name ?? ""}`.toLowerCase().includes(term.trim().toLowerCase());
