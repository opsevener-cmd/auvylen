import type {Metadata} from "next";
import {PurchaseStatus} from "@/components/credit-purchases";

export const metadata: Metadata = {title: "Credit purchase"};
export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;
const single = (value: string | string[] | undefined) => typeof value === "string" ? value : null;

// Stripe returns here with ?purchase=<id>&result=success|cancelled. result is only a hint
// for wording; payment status always comes from the API.
export default async function CreditPurchasePage({searchParams}: {searchParams: Promise<Search>}) {
  const search = await searchParams;
  return <PurchaseStatus purchaseId={single(search.purchase)} cancelled={single(search.result) === "cancelled"}/>;
}
