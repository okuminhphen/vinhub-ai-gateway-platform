export function policyVersionHref(policyId: string, version: string): string {
  return `/routing-policy?${new URLSearchParams({ policy_id: policyId, policy_version: version })}`;
}

export function routingPolicyTab(view: string | null) {
  return view === "experiments" ? "experiments" : "manual";
}
