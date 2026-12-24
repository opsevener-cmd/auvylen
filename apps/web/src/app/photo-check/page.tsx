import type {Metadata} from "next";
import {PhotoModels} from "@/components/photo-models";

export const metadata: Metadata = {title: "Photo check"};

export default function Page() {return <PhotoModels />;}
