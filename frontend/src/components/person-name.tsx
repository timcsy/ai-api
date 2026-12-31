import { type Named, nameOf } from "@/lib/person";

/** Every admin page names people this way, so one page can be matched with another. */
export function PersonName({ person }: { person: Named }) {
  const name = nameOf(person);
  return (
    <>
      <span className="block truncate">{name}</span>
      {name !== person.email && (
        <span className="block truncate text-xs font-normal text-muted-foreground">{person.email}</span>
      )}
    </>
  );
}
