import type {Metadata} from "next";
import {AuthPage} from "@/components/account-pages";

export const metadata: Metadata = {title: "Create account"};

export default async function Page({searchParams}: {searchParams: Promise<{next?: string | string[]}>}) {
  const {next} = await searchParams;
  return <AuthPage mode="register" next={typeof next === "string" ? next : undefined}/>;
}
