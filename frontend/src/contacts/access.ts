// Whether this signed-in person may use Recruiter contacts. The backend decides (owner-only while Hunter's terms are
// unclear, switchable in Admin > System); this asks once per user with a free endpoint that never calls a provider.
import { useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { call } from "../auth/http";

const asked = new Map<number, Promise<boolean>>();

export function useContactsAccess(): boolean {
  const { user } = useAuth();
  const [ok, setOk] = useState(false);
  useEffect(() => {
    if (!user) return;
    let live = true;
    if (!asked.has(user.id)) asked.set(user.id, call("/me/contacts/providers").then((r) => r.ok));
    asked.get(user.id)!.then((v) => live && setOk(v));
    return () => {
      live = false;
    };
  }, [user]);
  return !!user && ok;
}
