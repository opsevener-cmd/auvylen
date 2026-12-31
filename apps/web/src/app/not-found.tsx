import Link from "next/link";
import {Text} from "@/components/i18n/provider";

export default function NotFound() {
  return <section className="max-w-xl">
    <h1 className="text-3xl font-medium"><Text>{"Page not found"}</Text></h1>
    <p className="mt-6"><Text>{"This page doesn't exist or has moved."}</Text></p>
    <p className="mt-6 flex flex-wrap items-center gap-5"><Link className="button-primary" href="/photo-check"><Text>{"Check your photos"}</Text></Link><Link className="underline" href="/"><Text>{"Home"}</Text></Link></p>
  </section>;
}
