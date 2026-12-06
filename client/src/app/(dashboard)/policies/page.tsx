import { GuardrailPolicyWorkspace } from "../guardrail-policy/workspace";
import { RoutingPolicyWorkspace } from "../routing-policy/workspace";
import { PoliciesAccess } from "./policies-layout";

export default async function PoliciesPage({ searchParams }: {
  searchParams: Promise<{ tab?: string }>;
}) {
  const { tab } = await searchParams;
  return (
    <PoliciesAccess>
      {tab === "guardrail" ? <GuardrailPolicyWorkspace /> : <RoutingPolicyWorkspace />}
    </PoliciesAccess>
  );
}
