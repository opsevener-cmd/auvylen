import {cookies} from "next/headers";
import {HomePage} from "@/components/home-page";
import {features} from "@/lib/features";
import {hasSession} from "@/lib/session";

export default async function Home() {
  return <HomePage syntheticAvailable={features().syntheticAnalysis} signedIn={hasSession(await cookies())}/>;
}
