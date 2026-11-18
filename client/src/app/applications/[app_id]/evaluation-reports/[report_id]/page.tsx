import { SharedEvaluationPage } from "@/app/evaluations/shared-evaluation-page";

export default async function Page({ params }: { params: Promise<{ app_id: string; report_id: string }> }) {
  const { app_id, report_id } = await params;
  return <SharedEvaluationPage key={JSON.stringify([app_id, report_id])} appId={app_id} reportId={report_id} />;
}
