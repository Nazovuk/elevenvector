import Link from "next/link";

export interface FilterDefinition {
  name: string;
  label: string;
  value?: string;
  options: Array<[string, string]>;
}

export function FilterBar({ filters, preserve = {} }: {
  filters: FilterDefinition[];
  preserve?: Record<string, string | undefined>;
}) {
  return <form className="filter-bar" method="get">
    {Object.entries(preserve).map(([name, value]) => value
      ? <input key={name} type="hidden" name={name} value={value} />
      : null)}
    {filters.map((filter) => <label key={filter.name}>
      <span>{filter.label}</span>
      <select name={filter.name} defaultValue={filter.value ?? ""}>
        <option value="">All</option>
        {filter.options.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
      </select>
    </label>)}
    <button type="submit">Apply</button>
    <Link href="?">Reset</Link>
  </form>;
}
