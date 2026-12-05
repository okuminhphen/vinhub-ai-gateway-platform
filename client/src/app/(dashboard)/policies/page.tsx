import { redirect } from "next/navigation";

export default function LegacyPoliciesRedirect() {
  redirect("/routing-policy");
}
