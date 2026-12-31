import {cookies} from "next/headers";
import {HomePage} from "@/components/home-page";
import {hasSession} from "@/lib/session";

export default async function Home() {
  return <HomePage signedIn={hasSession(await cookies())}/>;
}
