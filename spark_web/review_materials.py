"""Keep the latest complete Talk observation separate from the adopted review basis.

A full scan may discover a newer post even when the agenda is locked. A
single-project refresh is an explicit, version-checked operation. It never
pulls another project's materials or runs a workflow.
"""
from . import (agenda_rounds, agenda_scan, async_scene, committee_agenda, execution_signals,
               forum_intake, forum_refresh, legacy, meeting_agenda, review_calendar as calendar,
               review_reconcile, weekly_roster)
from .storage import ReviewConflict, checksum
from . import review_impact, review_window

def record_failure(store, topic, stamp, reason):
    """Only pass local diagnostic strings here. Never persist exception bodies."""
    with store.transaction() as conn:
        calendar.put(conn, forum_intake.REVIEW_FAILURE + topic, dict(at=stamp, reason=reason))


def _newer(first, second):
    # Legacy panel caches sometimes carry a date without timezone. Those
    # markers may never displace a newer, complete forum observation.
    try:
        return bool(first) and (not second or agenda_scan._stamp(first) > agenda_scan._stamp(second))
    except (ValueError, TypeError, AttributeError):
        return False


def status(conn, topic, week):
    info = agenda_rounds.read(conn, topic, week)
    panel = calendar.get(conn, "panel_posts:" + topic)
    source = forum_intake.read(conn, topic)
    failure = calendar.get(conn, forum_intake.REVIEW_FAILURE + topic)
    basis = info.get("floor", 0)
    latest = basis
    observed = source.get("observed_at", "")
    changed = []
    evidence = source.get("review")
    # A separate, explicit refresh of all known posts can be newer than the
    # stored board observation. Never report that older observation as new.
    if _newer(panel.get("at"), observed):
        observed = panel["at"]
        latest = panel.get("floor", basis)
        if latest > basis:
            changed = [latest]
    elif evidence is not None:
        latest = evidence["latest"]
        known = info.get("execution_materials") or info.get("applicant_materials")
        current = evidence["materials"]
        if isinstance(known, dict) and known:
            changed = sorted(int(n) for n in current.keys() | known.keys() if current.get(n) != known.get(n))
            if info.get("bucket") == "in_progress" and evidence.get("impact"):
                changed = [n for n in changed if review_impact.requires_review(info, evidence["impact"], [n])]
        else:
            changed = sorted(int(n) for n in current if int(n) > basis)
        if "1" not in current and 1 not in changed:
            changed.insert(0, 1)
    elif source:
        # Earlier snapshots did not include semantic hashes. A floor gap is
        # observable, but edits cannot be inferred from redacted excerpts.
        posts = source.get("posts", {})
        owner = posts.get("1", {}).get("username", "").casefold()
        if owner:
            latest = max(int(n) for n, p in posts.items() if p.get("username", "").casefold() == owner)
            if latest > basis:
                changed = [latest]
    failed = bool(failure and not _newer(observed, failure["at"]))
    reason = ""
    if failed:
        reason = failure["reason"]
    elif changed:
        reason = "申请人材料有变化，请更新本项目并复核第 " + "、".join(map(str, changed)) + " 楼"
    return dict(observed_at=observed, latest_floor=latest, basis_floor=basis, changed_floors=changed,
                pending=bool(reason), reason=reason, complete=bool(observed and not failed),
                version=checksum([topic, week, calendar.material(info), latest, changed, reason,
                                  evidence if changed else None]))


def guard(conn, topic, week):
    """Run inside the same SQLite write transaction as the opinion."""
    info = agenda_rounds.read(conn, topic, week)
    if info.get("bucket") not in ("in_progress", "pending", "pre_review", "submitted"):
        return
    state = status(conn, topic, week)
    if state["pending"]:
        raise ReviewConflict(state["reason"] + "。本次未提交，请保留输入。")


def suspended(conn, topic, week):
    """A later capture can suspend an automatic tally, never rewrite a past decision."""
    if not committee_agenda.TOPIC.fullmatch(str(topic)):
        return False
    event = calendar.get(conn, calendar.EVENT + week)
    if calendar.closed_for(event, topic):
        return topic in event.get("suspended", ())
    if conn.execute("SELECT 1 FROM agenda_rounds WHERE topic_id=? AND week>? LIMIT 1",
                    (topic, week)).fetchone():
        return False
    state = status(conn, topic, week)
    if not state["changed_floors"]:
        return False
    info = agenda_rounds.read(conn, topic, week)
    return bool(info and not agenda_rounds.closed(conn, topic, week, info))


def align_correction(conn, topic, week, info, card):
    """A manual correction before the late observation already opened a new seat.

    Reuse that empty seat only when the freshly detected scene agrees and
    nobody has submitted against the provisional evidence.
    """
    if (not info.get("execution_override") or "调整评审事项" not in info.get("change", "")
            or info.get("execution_ballots") or agenda_rounds.effective(conn, topic, week)):
        return
    signal = execution_signals.describe(conn, topic, week)
    if signal.get("scene") == info["execution_override"]:
        info.update(floor=card["latest_op_floor"], body=card["body_hash"], latest_hash=card["latest_hash"],
                    execution_materials=card["execution_materials"])
        agenda_rounds.write(conn, topic, week, info)


def _target(store, conn, topic, week, now):
    if meeting_agenda.week_start(now) != week:
        raise ReviewConflict("仅可更新当前材料周的项目，请核对补评归属")
    board = (legacy.load_cache() or {}).get("classified") or {}
    info = store.agenda_context(topic, week, connection=conn)
    bucket = info.get("bucket")
    stage = committee_agenda.stages(board).get(topic)
    if bucket == "pre_review" and not stage:
        board = board.get("spark_program") or {}
    elif stage != bucket or bucket not in agenda_rounds.BUCKETS:
        raise ReviewConflict("项目阶段已变化，请刷新上会项目")
    post = next((row for row in board.get(bucket, []) if str(row.get("id")) == topic), None)
    roster = weekly_roster.snapshot(conn, week).get("members", {}).get(topic, {})
    if not post or roster.get("terminal_stage"):
        raise ReviewConflict("项目不在当前评审名册，请刷新上会项目")
    if calendar.live_week(conn, "") or calendar.get(conn, calendar.EVENT + week).get("status") == "finished":
        raise ReviewConflict("实时会议进行中或本期已结束，不能替换材料")
    pair = review_reconcile.links(conn).get((week, topic))
    # The original period retains the merged votes. Once it is closed,
    # the next period may inspect new evidence even before the first vote.
    if not (pair and pair["later"] == week and
            calendar.closed_for(calendar.get(conn, calendar.EVENT + pair["owner"]), topic)):
        review_reconcile.guard(conn, topic, week, archive=True)
    if calendar.input_routes(conn, week, now).get(topic, {}).get("week", week) != week:
        raise ReviewConflict("项目正在原期补评，请先核对评审归属")
    if info["closed"] or info.get("prior_publication"):
        raise ReviewConflict("该轮已发布，请先核对新申请并开启新一轮评审")
    if async_scene._has_resolution(conn, topic, week, info["number"], legacy.decision_meetings(conn), refresh=True):
        raise ReviewConflict("本轮已有决议，请先核对会议纪要")
    if next(agenda_rounds.decision_drafts(conn, week, topic), None):
        raise ReviewConflict("本轮已有回复草稿，请先核对审阅队列")
    return post, bucket, info["token"]


def refresh(store, topic, week, actor, *, fetch, clock):
    """Fetch without holding a database lock. Apply only if the same seat remains open."""
    meeting_agenda.opinion_key(topic, week)
    if not forum_refresh.claim("manual"):
        raise ReviewConflict("正在采集论坛材料，请稍后重试")
    try:
        with store.read_snapshot() as conn:
            target = _target(store, conn, topic, week, clock())
        post, bucket, _ = target
        try:
            source = fetch(topic)
        except Exception:
            reason = "获取 Talk 主题失败，请稍后重试"
            record_failure(store, topic, clock(), reason)
            raise ReviewConflict(reason) from None
        stamp = clock()
        try:
            try:
                data = agenda_scan._prepare(post, source, stamp, bucket)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                raise agenda_scan._KeepOriginal("论坛返回格式或时间无效") from None
            with store.transaction() as conn, legacy._LOCK:
                if target != _target(store, conn, topic, week, clock()):
                    raise ReviewConflict("读取期间名册、轮次或委员意见变化，请刷新后重试")
                forum_intake.capture(store, post, source, stamp, connection=conn)
                review_window.begin_independent(conn, week, topic, stamp)
                before = agenda_rounds.read(conn, topic, week)
                agenda_scan._commit(conn, topic, week, before, data, explicit=True)
                result = status(conn, topic, week)
                store.audit_in(conn, actor, "review_topic_refreshed", topic, dict(
                    week=week, before=before.get("floor"), after=result["basis_floor"], version=result["version"]))
        except (agenda_scan._KeepOriginal, forum_intake.IntakeError) as exc:
            reason = "核对论坛材料失败，" + str(exc)
            record_failure(store, topic, stamp, reason)
            raise ReviewConflict(reason) from None
        legacy.merge_scanned_topic(topic, *data)
        return result
    finally:
        forum_refresh.release()
