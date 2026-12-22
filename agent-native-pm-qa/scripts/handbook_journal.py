"""Private write-ahead state, under the existing map lock. No document text or tokens."""

import secrets

if __package__:
    from .handbook_config import check
    from .pmqa_graph import digest, read, save
else:
    from handbook_config import check
    from pmqa_graph import digest, read, save


class Journal:
    def __init__(self, folder, route, target, data, cases, wanted, receipts):
        self.path = folder / "handbook-pending.json"
        self.pending = read(self.path, {})
        self.route = route
        self.meta = {
            "destination": target.destination,
            "task": data["task"],
            "topic": data["topic"],
            "entries": sorted(data["entries"]),
            "cases": sorted(cases),
            "content": digest(wanted),
        }
        self.binding = digest(self.meta)
        # A previous receipt may be durable even when removal of the journal failed.
        for key, op in list(self.pending.items()):
            if op["operation_id"] == receipts.get(key, {}).get("operation_id"):
                del self.pending[key]
                continue
            if (
                op["destination"] == target.destination
                and op["topic"] == data["topic"]
                and cases.intersection(op["cases"])
            ):
                check(key == route, "同一规则有未完成的写入，请先核对原章节，不能换标题追加")
        self.previous = self.pending.get(route)
        if self.previous:
            check(
                self.previous["topic"] == data["topic"] and set(self.previous["cases"]) <= cases,
                "未完成写入涉及未纳入本次核对的规则",
            )

    def prepare(self, revision):
        if self.previous:
            check(
                self.previous["phase"] == "prepared" and self.previous["before"] == revision,
                "上次写入结果未核清，请先回读原版本与原任务，不覆盖文档",
            )
        self.pending[self.route] = dict(
            self.meta, operation_id=secrets.token_hex(12), phase="prepared", before=revision
        )
        save(self.path, self.pending)

    def receipt(self, result, anchor, baseline):
        """A matching human paragraph or an intent alone never proves authorship."""
        revision = result["revision"]
        if result["operation"] != "unchanged":
            op = self.pending[self.route]
            op.update(phase="verified", after=revision, anchor=anchor)
            save(self.path, self.pending)
        elif self.previous:
            op = self.previous
            if op["phase"] == "verified":
                check(
                    op["after"] == revision
                    and op["anchor"] == anchor
                    and all(op[k] == v for k, v in self.meta.items()),
                    "补回执时任务、证据或文档已变化，保留待办，不接管章节",
                )
                result["recovered"] = True
            else:
                check(all(op[k] == v for k, v in self.meta.items()), "上次写入未确认，请先按原任务核对")
                anchor = None
                result["ownership_unconfirmed"] = True
        else:
            op = {"operation_id": secrets.token_hex(12)}
            if not baseline or baseline["anchor"] != anchor or baseline["content"] != self.meta["content"]:
                anchor = None
        return dict(self.meta, anchor=anchor, revision=revision, operation_id=op["operation_id"])

    def finish(self):
        if self.route in self.pending:
            del self.pending[self.route]
            save(self.path, self.pending)
