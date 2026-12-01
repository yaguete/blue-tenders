"""Métodos de cuenta. FileStore y SupabaseStore comparten la firma.

En Postgres cada llamada toca su fila. En el JSON local se lee y se escribe el fichero:
la demo no tiene dos peticiones a la vez.
"""

from uuid import uuid4

from app.accounts.profile import iso_now

_FILE = {
    "organizations": "organizations",
    "memberships": "memberships",
    "user_prefs": "user_prefs",
    "saved_opportunities": "saved",
    "saved_searches": "alerts",
    "opportunity_dismissals": "dismissals",
    "account_events": "account_events",
    "edition_subscriptions": "edition_subscriptions",
    "calendar_tokens": "calendar_tokens",
    "email_outbox": "email_outbox",
    "email_suppressions": "suppressions",
    "cordis_orgs": "cordis_orgs",
}

_SAVED_DEFAULTS = {
    "status": "watching",
    "note": "",
    "seen_at": None,
    "seen_snapshot": None,
    "title": None,
    "reminders_sent": [],
}


def _pg(store) -> bool:
    return hasattr(store, "client")


class AccountRecords:
    def touch_user(self, user_id: str, email: str, *, is_anonymous: bool = False) -> dict:
        current = self.prefs(user_id)
        if current:
            if email and current.get("email") != email:
                current["email"] = email
                self._write("user_prefs", current, "user_id")
            return current
        row = {
            "user_id": user_id,
            "email": email or "",
            "onboarded_at": None,
            "onboarding_skipped": False,
            "updates_seen_at": None,
            "is_internal": False,
            "is_anonymous": is_anonymous,
            "created_at": iso_now(),
        }
        self._insert("user_prefs", row)
        if not is_anonymous:
            self.add_event(user_id, "account_created")
        return row

    def prefs(self, user_id: str) -> dict | None:
        return self._one("user_prefs", "user_id", user_id)

    def set_prefs(self, user_id: str, **fields) -> dict:
        row = self.prefs(user_id) or {"user_id": user_id, "email": "", "created_at": iso_now()}
        row.update(fields)
        self._write("user_prefs", row, "user_id")
        return row

    def organization_for(self, user_id: str) -> dict | None:
        link = self._one("memberships", "user_id", user_id)
        if not link:
            return None
        return self._one("organizations", "id", link.get("org_id"))

    def save_organization(self, user_id: str, fields: dict) -> dict:
        """Crea o edita la organización de este usuario. Nunca se une a otra por PIC."""
        current = self.organization_for(user_id)
        now = iso_now()
        if current is None:
            org_id = str(uuid4())
            current = {"id": org_id, "created_at": now, **fields, "updated_at": now}
            self._insert("organizations", current)
            self._insert(
                "memberships",
                {"user_id": user_id, "org_id": org_id, "role": "owner", "created_at": now},
            )
            return current
        current.update(fields)
        current["updated_at"] = now
        self._write("organizations", current, "id")
        return current

    def saved_row(self, user_id: str, opportunity_id: str) -> dict | None:
        for row in self._where("saved_opportunities", "user_id", user_id):
            if row.get("opportunity_id") == opportunity_id:
                return _saved(row)
        return None

    def saved_rows(self, user_id: str) -> list[dict]:
        return [_saved(row) for row in self._where("saved_opportunities", "user_id", user_id)]

    def all_saved(self) -> list[dict]:
        return [_saved(row) for row in self._all("saved_opportunities")]

    def save_item(
        self,
        user_id: str,
        opportunity_id: str,
        title: str | None,
        reminders: list[int],
        *,
        reminder_deadline: str | None = None,
        seen_snapshot: dict | None = None,
    ) -> dict:
        current = self.saved_row(user_id, opportunity_id)
        now = iso_now()
        if current:
            current["title"] = title or current.get("title")
            self._write_saved(current)
            return current
        row = {
            "user_id": user_id,
            "opportunity_id": opportunity_id,
            "title": title,
            "status": "watching",
            "note": "",
            "seen_at": now if seen_snapshot else None,
            "seen_snapshot": seen_snapshot,
            "reminders_sent": reminders,
            "reminder_deadline": reminder_deadline,
            "created_at": now,
            "updated_at": now,
        }
        self._insert("saved_opportunities", row)
        return row

    def update_saved(self, user_id: str, opportunity_id: str, **fields) -> dict | None:
        row = self.saved_row(user_id, opportunity_id)
        if row is None:
            return None
        row.update(fields)
        row["updated_at"] = iso_now()
        self._write_saved(row)
        return row

    def unsave(self, user_id: str, opportunity_id: str) -> None:
        self._delete_saved(user_id, opportunity_id)

    def alerts_for(self, user_id: str) -> list[dict]:
        return self._where("saved_searches", "user_id", user_id)

    def alerts_due(self, cadence: str) -> list[dict]:
        return [
            row
            for row in self._all("saved_searches")
            if row.get("cadence") == cadence and not row.get("paused") and row.get("consent_at")
        ]

    def get_alert(self, alert_id: str) -> dict | None:
        return self._one("saved_searches", "id", alert_id)

    def upsert_alert(self, row: dict) -> dict:
        self._write("saved_searches", row, "id")
        return row

    def delete_alert(self, user_id: str, alert_id: str) -> None:
        row = self.get_alert(alert_id)
        if row and row.get("user_id") == user_id:
            self._delete("saved_searches", "id", alert_id)

    def suppressions(self) -> list[dict]:
        return self._all("email_suppressions")

    def add_suppression(self, alert_id: str, email: str | None) -> None:
        self._write(
            "email_suppressions",
            {"id": alert_id, "email": email, "created_at": iso_now()},
            "id",
        )

    def clear_suppressions(self, *, alert_id: str | None = None, email: str | None = None) -> None:
        if _pg(self):
            if alert_id:
                self.client.table("email_suppressions").delete().eq("id", alert_id).execute()
            if email:
                self.client.table("email_suppressions").delete().eq("email", email).execute()
            return
        rows = []
        for row in self.suppressions():
            if alert_id and row.get("id") == alert_id:
                continue
            if email and row.get("email") and row.get("email") == email:
                continue
            rows.append(row)
        data = self.load()
        data["suppressions"] = rows
        self.save(data)

    def dismiss(self, user_id: str, opportunity_id: str, reason: str) -> dict:
        row = {
            "user_id": user_id,
            "opportunity_id": opportunity_id,
            "reason": reason,
            "created_at": iso_now(),
        }
        self._write_dismissal(row)
        return row

    def dismissed_ids(self, user_id: str) -> set[str]:
        return {row.get("opportunity_id") for row in self._where("opportunity_dismissals", "user_id", user_id)}

    def dismissals_for(self, user_id: str) -> list[dict]:
        return self._where("opportunity_dismissals", "user_id", user_id)

    def all_dismissals(self) -> list[dict]:
        return self._all("opportunity_dismissals")

    def add_event(self, user_id: str, kind: str, opportunity_id: str | None = None, metadata: dict | None = None) -> dict:
        row = {
            "id": uuid4().hex[:16],
            "user_id": user_id,
            "kind": kind,
            "opportunity_id": opportunity_id,
            "metadata": metadata or {},
            "created_at": iso_now(),
        }
        self._insert("account_events", row)
        return row

    def events_for(self, user_id: str) -> list[dict]:
        return self._where("account_events", "user_id", user_id)

    def recent_events(self, since_iso: str) -> list[dict]:
        return [row for row in self._all("account_events") if (row.get("created_at") or "") >= since_iso]

    def calendar_token(self, user_id: str) -> str:
        row = self._one("calendar_tokens", "user_id", user_id)
        if row and row.get("token"):
            return row["token"]
        token = uuid4().hex
        self._write("calendar_tokens", {"user_id": user_id, "token": token, "created_at": iso_now()}, "user_id")
        return token

    def user_for_calendar_token(self, token: str) -> str | None:
        if _pg(self):
            rows = (
                self.client.table("calendar_tokens").select("user_id").eq("token", token).limit(1).execute().data
                or []
            )
            return rows[0]["user_id"] if rows else None
        for row in self._all("calendar_tokens"):
            if row.get("token") == token:
                return row.get("user_id")
        return None

    def edition_subscribe(self, user_id: str, scope: str, scope_id: str) -> dict:
        row = {"user_id": user_id, "scope": scope, "scope_id": scope_id, "created_at": iso_now()}
        self._write_edition(row)
        return row

    def edition_unsubscribe(self, user_id: str, scope: str, scope_id: str) -> None:
        rows = [
            row
            for row in self.edition_for(user_id)
            if not (row.get("scope") == scope and row.get("scope_id") == scope_id)
        ]
        self._replace_user_editions(user_id, rows)

    def edition_for(self, user_id: str) -> list[dict]:
        return self._where("edition_subscriptions", "user_id", user_id)

    def all_editions(self) -> list[dict]:
        return self._all("edition_subscriptions")

    def put_outbox(self, row: dict) -> None:
        row.setdefault("id", uuid4().hex[:16])
        row.setdefault("status", "held")
        row.setdefault("created_at", iso_now())
        self._insert("email_outbox", row)

    def list_outbox(self, limit: int = 50) -> list[dict]:
        rows = self._all("email_outbox")
        rows.sort(key=lambda row: row.get("created_at") or "", reverse=True)
        return rows[:limit]

    def replace_cordis_directory(self, rows: list[dict]) -> None:
        """El directorio completo no va al JSON local: allí el lookup usa los proyectos del corte."""
        if not _pg(self) or not rows:
            return
        for start in range(0, len(rows), 500):
            self.client.table("cordis_orgs").upsert(rows[start : start + 500]).execute()

    def search_cordis_orgs(self, query: str, limit: int = 3) -> list[dict]:
        if not _pg(self):
            return []
        text = query.strip()
        if text.isdigit():
            found = self.client.table("cordis_orgs").select("*").eq("pic", text).limit(limit).execute().data or []
            return found
        from app.accounts.profile import name_norm

        tokens = name_norm(text).split()
        if not tokens:
            return []
        rows = (
            self.client.table("cordis_orgs")
            .select("*")
            .text_search("name_norm", " ".join(tokens), {"config": "simple", "type": "plain"})
            .limit(limit)
            .execute()
            .data
            or []
        )
        matched = [row for row in rows if all(token in (row.get("name_norm") or "") for token in tokens)]
        matched.sort(key=lambda row: (-int(row.get("projects_total") or 0), row.get("name") or ""))
        return matched[:limit]

    def history_since(self, opportunity_ids: list[str], since: str | None) -> list[dict]:
        if not opportunity_ids:
            return []
        if _pg(self):
            rows = (
                self.client.table("field_history")
                .select("opportunity_id,field,old_value,new_value,changed_at")
                .in_("opportunity_id", opportunity_ids)
                .execute()
                .data
                or []
            )
        else:
            wanted = set(opportunity_ids)
            rows = [row for row in self.load().get("field_history") or [] if row.get("opportunity_id") in wanted]
        if not since:
            return rows
        return [row for row in rows if (row.get("changed_at") or "") > since]

    def export_account(self, user_id: str) -> dict:
        return {
            "profile": self.organization_for(user_id),
            "prefs": self.prefs(user_id),
            "saved": self.saved_rows(user_id),
            "alerts": self.alerts_for(user_id),
            "dismissals": self.dismissals_for(user_id),
            "edition_subscriptions": self.edition_for(user_id),
            "events": self.events_for(user_id),
        }

    def delete_account(self, user_id: str) -> None:
        org = self.organization_for(user_id)
        email = (self.prefs(user_id) or {}).get("email")
        for alert in self.alerts_for(user_id):
            self._delete("saved_searches", "id", alert.get("id"))
            self._delete("email_suppressions", "id", alert.get("id"))
        if email:
            self.clear_suppressions(email=email)
        for table in (
            "saved_opportunities",
            "opportunity_dismissals",
            "account_events",
            "edition_subscriptions",
            "calendar_tokens",
            "email_outbox",
            "memberships",
            "user_prefs",
        ):
            self._delete(table, "user_id", user_id)
        if org:
            others = [row for row in self._all("memberships") if row.get("org_id") == org.get("id")]
            if not others:
                self._delete("organizations", "id", org.get("id"))
        if hasattr(self, "delete_user_assistant"):
            self.delete_user_assistant(user_id)

    def repoint(self, follow) -> int:
        """`follow(opportunity_id) -> id vigente`. Une la fila con más estado si ya existía."""
        moved = 0
        for row in list(self.all_saved()):
            target = follow(row.get("opportunity_id"))
            if not target or target == row.get("opportunity_id"):
                continue
            other = self.saved_row(row["user_id"], target)
            if other is None:
                self._delete_saved(row["user_id"], row["opportunity_id"])
                row["opportunity_id"] = target
                self._insert("saved_opportunities", row)
            else:
                kept, dropped = _merge_saved(other, row)
                loser = dropped.get("opportunity_id")
                kept = dict(kept)
                kept["opportunity_id"] = target
                self._delete_saved(row["user_id"], loser)
                if loser != row.get("opportunity_id"):
                    self._delete_saved(row["user_id"], row["opportunity_id"])
                self._write_saved(kept)
            moved += 1
        for row in self.all_dismissals():
            target = follow(row.get("opportunity_id"))
            if not target or target == row.get("opportunity_id"):
                continue
            self._delete_dismissal(row["user_id"], row["opportunity_id"])
            if target not in self.dismissed_ids(row["user_id"]):
                row["opportunity_id"] = target
                self._write_dismissal(row)
            moved += 1
        for row in self.all_editions():
            if row.get("scope") != "opportunity":
                continue
            target = follow(row.get("scope_id"))
            if not target or target == row.get("scope_id"):
                continue
            self.edition_unsubscribe(row["user_id"], "opportunity", row["scope_id"])
            self.edition_subscribe(row["user_id"], "opportunity", target)
            moved += 1
        return moved

    def purge_events(self, before_iso: str) -> int:
        if _pg(self):
            self.client.table("account_events").delete().lt("created_at", before_iso).execute()
            return 0
        kept = [row for row in self._all("account_events") if (row.get("created_at") or "") >= before_iso]
        gone = len(self._all("account_events")) - len(kept)
        if gone:
            data = self.load()
            data["account_events"] = kept
            self.save(data)
        return gone

    def purge_outbox(self, before_iso: str) -> int:
        if _pg(self):
            self.client.table("email_outbox").delete().lt("created_at", before_iso).execute()
            return 0
        kept = [row for row in self._all("email_outbox") if (row.get("created_at") or "") >= before_iso]
        gone = len(self._all("email_outbox")) - len(kept)
        if gone:
            data = self.load()
            data["email_outbox"] = kept
            self.save(data)
        return gone

    def anonymous_before(self, before_iso: str) -> list[str]:
        """Anónimos sin actividad desde `before`. La actividad es el último evento o el alta."""
        latest: dict[str, str] = {}
        for row in self._all("user_prefs"):
            if row.get("is_anonymous"):
                latest[row["user_id"]] = row.get("created_at") or ""
        for row in self._all("account_events"):
            user_id = row.get("user_id")
            if user_id in latest and (row.get("created_at") or "") > latest[user_id]:
                latest[user_id] = row["created_at"]
        return [user_id for user_id, stamp in latest.items() if stamp < before_iso]

    def opportunities_by_ids(self, ids: list[str]):
        from app.models.opportunity import Opportunity

        wanted = [item for item in ids if item]
        if not wanted:
            return []
        if _pg(self):
            rows = self.client.table("opportunities").select("*").in_("id", wanted).execute().data or []
            return [Opportunity.model_validate(row) for row in rows]
        found = set(wanted)
        return [item for item in self.opportunities() if item.id in found]

    def count_created_since(self, since: str | None) -> int:
        if not since:
            return 0
        if _pg(self):
            response = (
                self.client.table("opportunities")
                .select("id", count="exact", head=True)
                .gt("created_at", since)
                .limit(0)
                .execute()
            )
            return int(response.count or 0)
        from app.alerts.digest import _after

        return sum(1 for item in self.opportunities() if _after(item, since))

    def opportunities_created_since(self, since: str | None):
        from app.models.opportunity import Opportunity

        if not since:
            return []
        if _pg(self):
            rows = (
                self.client.table("opportunities").select("*").gt("created_at", since).limit(200).execute().data
                or []
            )
            return [Opportunity.model_validate(row) for row in rows]
        from app.alerts.digest import _after

        return [item for item in self.opportunities() if _after(item, since)]

    def participations_for_pic(self, pic: str) -> list[dict]:
        if not pic:
            return []
        if _pg(self):
            from app.store import flat_participation

            parts = (
                self.client.table("partner_participations").select("*").eq("org_id", pic).execute().data or []
            )
            if not parts:
                return []
            project_ids = [row["project_id"] for row in parts if row.get("project_id")]
            projects = {
                row["id"]: row
                for row in (
                    self.client.table("partner_projects").select("*").in_("id", project_ids).execute().data or []
                )
            }
            orgs = self.client.table("partner_orgs").select("*").eq("id", pic).limit(1).execute().data or []
            org = orgs[0] if orgs else {"id": pic, "pic": pic, "name": pic}
            return [flat_participation(part, org, projects[part["project_id"]]) for part in parts if part.get("project_id") in projects]
        return [row for row in self.cordis_participations() if str(row.get("pic") or "") == str(pic)]

    def _all(self, table: str) -> list[dict]:
        if _pg(self):
            rows: list[dict] = []
            start = 0
            while True:
                batch = self.client.table(table).select("*").range(start, start + 999).execute().data or []
                rows.extend(batch)
                if len(batch) < 1000:
                    return rows
                start += 1000
        data = self.load()
        return list(data.get(_FILE[table]) or [])

    def _where(self, table: str, column: str, value) -> list[dict]:
        if _pg(self):
            return self.client.table(table).select("*").eq(column, value).execute().data or []
        return [row for row in self._all(table) if row.get(column) == value]

    def _one(self, table: str, column: str, value) -> dict | None:
        rows = self._where(table, column, value)
        return rows[0] if rows else None

    def _insert(self, table: str, row: dict) -> None:
        if _pg(self):
            self.client.table(table).insert(row).execute()
            return
        data = self.load()
        data.setdefault(_FILE[table], []).append(row)
        self.save(data)

    def _write(self, table: str, row: dict, key: str) -> None:
        if _pg(self):
            self.client.table(table).upsert(row).execute()
            return
        data = self.load()
        rows = [item for item in data.get(_FILE[table]) or [] if item.get(key) != row.get(key)]
        rows.append(row)
        data[_FILE[table]] = rows
        self.save(data)

    def _delete(self, table: str, column: str, value) -> None:
        if value is None:
            return
        if _pg(self):
            self.client.table(table).delete().eq(column, value).execute()
            return
        data = self.load()
        data[_FILE[table]] = [row for row in data.get(_FILE[table]) or [] if row.get(column) != value]
        self.save(data)

    def _replace(self, table: str, rows: list[dict]) -> None:
        if _pg(self):
            existing = self._all(table)
            key = "user_id" if table in {"user_prefs", "calendar_tokens"} else "id"
            if table == "email_suppressions":
                key = "id"
            ids = [row.get(key) for row in existing if row.get(key)]
            if ids:
                self.client.table(table).delete().in_(key, ids).execute()
            if rows:
                self.client.table(table).insert(rows).execute()
            return
        data = self.load()
        data[_FILE[table]] = rows
        self.save(data)

    def _write_saved(self, row: dict) -> None:
        if _pg(self):
            self.client.table("saved_opportunities").upsert(row).execute()
            return
        data = self.load()
        rows = [
            item
            for item in data.get("saved") or []
            if not (item.get("user_id") == row["user_id"] and item.get("opportunity_id") == row["opportunity_id"])
        ]
        rows.append(row)
        data["saved"] = rows
        self.save(data)

    def _delete_saved(self, user_id: str, opportunity_id: str) -> None:
        if _pg(self):
            self.client.table("saved_opportunities").delete().eq("user_id", user_id).eq(
                "opportunity_id", opportunity_id
            ).execute()
            return
        data = self.load()
        data["saved"] = [
            row
            for row in data.get("saved") or []
            if not (row.get("user_id") == user_id and row.get("opportunity_id") == opportunity_id)
        ]
        self.save(data)

    def _write_dismissal(self, row: dict) -> None:
        if _pg(self):
            self.client.table("opportunity_dismissals").upsert(row).execute()
            return
        data = self.load()
        rows = [
            item
            for item in data.get("dismissals") or []
            if not (item.get("user_id") == row["user_id"] and item.get("opportunity_id") == row["opportunity_id"])
        ]
        rows.append(row)
        data["dismissals"] = rows
        self.save(data)

    def _delete_dismissal(self, user_id: str, opportunity_id: str) -> None:
        if _pg(self):
            self.client.table("opportunity_dismissals").delete().eq("user_id", user_id).eq(
                "opportunity_id", opportunity_id
            ).execute()
            return
        data = self.load()
        data["dismissals"] = [
            row
            for row in data.get("dismissals") or []
            if not (row.get("user_id") == user_id and row.get("opportunity_id") == opportunity_id)
        ]
        self.save(data)

    def _write_edition(self, row: dict) -> None:
        if _pg(self):
            self.client.table("edition_subscriptions").upsert(row).execute()
            return
        data = self.load()
        rows = [
            item
            for item in data.get("edition_subscriptions") or []
            if not (
                item.get("user_id") == row["user_id"]
                and item.get("scope") == row["scope"]
                and item.get("scope_id") == row["scope_id"]
            )
        ]
        rows.append(row)
        data["edition_subscriptions"] = rows
        self.save(data)

    def _replace_user_editions(self, user_id: str, rows: list[dict]) -> None:
        if _pg(self):
            self.client.table("edition_subscriptions").delete().eq("user_id", user_id).execute()
            if rows:
                self.client.table("edition_subscriptions").insert(rows).execute()
            return
        data = self.load()
        data["edition_subscriptions"] = [
            item for item in data.get("edition_subscriptions") or [] if item.get("user_id") != user_id
        ]
        data["edition_subscriptions"].extend(rows)
        self.save(data)


def _saved(row: dict) -> dict:
    out = dict(row)
    if not out.get("created_at") and out.get("at"):
        out["created_at"] = out["at"]
    for key, value in _SAVED_DEFAULTS.items():
        out.setdefault(key, list(value) if isinstance(value, list) else value)
    if not isinstance(out.get("reminders_sent"), list):
        out["reminders_sent"] = []
    return out


_STATUS_RANK = {"watching": 0, "preparing": 1, "submitted": 2, "lost": 3, "dropped": 3, "won": 4}


def _merge_saved(left: dict, right: dict) -> tuple[dict, dict]:
    """Se queda la fila que va más adelante. Las notas se unen."""
    rank_left = _STATUS_RANK.get(left.get("status") or "", 0)
    rank_right = _STATUS_RANK.get(right.get("status") or "", 0)
    kept, other = (left, right) if rank_left >= rank_right else (right, left)
    notes = [note for note in (kept.get("note"), other.get("note")) if note]
    if len(notes) == 2 and notes[0] != notes[1]:
        kept["note"] = "\n".join(notes)
    sent = sorted(set(kept.get("reminders_sent") or []) | set(other.get("reminders_sent") or []))
    kept["reminders_sent"] = sent
    return kept, other
