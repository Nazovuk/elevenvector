import Link from "next/link";

export default function NotFound() {
  return <div className="error-screen"><p className="eyebrow">Not found</p><h1>No canonical record matches this route</h1><p>The fixture may not be loaded in the connected database, or the identifier is invalid.</p><Link href="/">Return to Today</Link></div>;
}
