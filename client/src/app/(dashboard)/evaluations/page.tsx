import { Suspense } from "react";
import { EvaluationPage } from "@/app/evaluations/evaluation-page";

export default function Page() {
  return <Suspense fallback={<p role="status">Đang mở Evaluation…</p>}><EvaluationPage /></Suspense>;
}
