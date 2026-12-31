import type {Metadata} from "next";
import {AuthPage} from "@/components/account-pages";

export const metadata: Metadata = {title: "Sign in"};

export default async function Page({searchParams}: {searchParams: Promise<{next?: string | string[]}>}) {
  const {next} = await searchParams;
  return <AuthPage mode="login" next={typeof next === "string" ? next : undefined}/>;
}
