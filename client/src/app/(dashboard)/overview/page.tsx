import { Suspense } from "react";
import OverviewPage from "@/app/overview/overview-page";

export default function Page() {
  return <Suspense><OverviewPage /></Suspense>;
}
