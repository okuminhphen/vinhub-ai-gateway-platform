import { PoliciesAccess } from "../policies/policies-layout";
import { GuardrailPolicyWorkspace } from "./workspace";

export default function GuardrailPolicyPage() {
  return (
    <PoliciesAccess>
      <GuardrailPolicyWorkspace />
    </PoliciesAccess>
  );
}
