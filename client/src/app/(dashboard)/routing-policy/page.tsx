import { PoliciesAccess } from "../policies/policies-layout";
import { RoutingPolicyWorkspace } from "./workspace";

export default async function RoutingPolicyPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { policy_id: policyId, policy_version: policyVersion } = await searchParams;
  const target = typeof policyId === "string" && typeof policyVersion === "string" ? { policyId, policyVersion } : undefined;
  return (
    <PoliciesAccess>
      <RoutingPolicyWorkspace key={target ? `${target.policyId}/${target.policyVersion}` : "library"} target={target} />
    </PoliciesAccess>
  );
}
