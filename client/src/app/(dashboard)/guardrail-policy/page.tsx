import { redirect } from "next/navigation";

export default function GuardrailPolicyPage() {
  redirect("/policies?tab=guardrail");
}
