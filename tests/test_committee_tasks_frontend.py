"""Offline task-to-project and task-to-draft navigation, with deliberately late responses."""
import json
import os
import re
from pathlib import Path
import unittest
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parents[1] / 'spark_web' / 'static'
WEEK = '2026-12-23'


class CommitteeWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright required')
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        exe = os.environ.get('SPARK_TEST_CHROMIUM', pw.chromium.executable_path)
        if not Path(exe).is_file():
            raise unittest.SkipTest('Chromium required')
        cls.browser = pw.chromium.launch(executable_path=exe, headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.errors, self.urls, self.responses = [], [], {}
        self.member = 'xingtianchunyan'
        self.drafts = [dict(id=n, topic_id='118', topic_bucket='pending', title='Same', reply_week=WEEK,
                           viewer_status='pending', reply_number=n, round_number=1, draft_content='Text '+str(n),
                           approvals=[], reviewers=[], comments=[], history=[], other_reviews=[]) for n in (2, 9)]
        ctx = self.browser.new_context(offline=True, service_workers='block')
        self.addCleanup(ctx.close)
        ctx.route('**/*', self.serve)
        p = self.p = ctx.new_page()
        p.on('pageerror', lambda e: self.errors.append(str(e)))
        p.set_default_timeout(12000)
        p.goto('https://workbench.invalid/', timeout=60000)
        for name in ('talk_brief.js','committee_tasks.js','app.js','publication_work.js'):
            js = (ROOT/name).read_text(encoding='utf8')
            p.add_script_tag(content=re.sub(r'(?m)^loadInitialWorkbench\(\).*', '', js))
        p.evaluate("""async () => {
          state={session:{username:'tester',role:'operator',committee_member:true,forum_username:'@Xingtianchunyan'},
            records:[],board:{classified:{}},meetings:[],config:{team_mode:true}};
          await CommitteeTasks.refresh();
        }""")

    def serve(self, route):
        url = urlsplit(route.request.url)
        if url.hostname!='workbench.invalid':
            return route.abort()
        if url.path=='/':
            html=(ROOT/'index.html').read_text(encoding='utf8')
            return route.fulfill(body=re.sub(r'<script.*?</script>', '', html), content_type='text/html')
        if url.path.startswith('/static/'):
            return route.fulfill(path=ROOT/Path(url.path).name)
        self.urls.append(url.path)
        if url.path in self.responses:
            return route.fulfill(json=self.responses[url.path])
        if url.path=='/api/committee-tasks':
            review=dict(title='Same', topic_id='118', draft_id=9, kind='review', next='核对原文', week=WEEK,
                        status='待审阅 · 同意措辞', missing=['A'], automatic=['B'])
            vote=dict(kind='vote', week=WEEK, title='<img src=x onerror=alert(1)>', topic_id='118',
                      next='跟进未表决委员', status='仅留言', missing=['A'])
            return route.fulfill(json=dict(tasks=dict(waiting=[vote],review=[review]),member=self.member,week=WEEK))
        if url.path=='/api/committee-tasks/detail':
            topic=parse_qs(url.query)['topic_id'][0]
            focus=dict(scene='验收',items=[dict(label='交付物',value='测试材料',floor=4)],
                       funds=[dict(label='本次申请',value='待核对')])
            return route.fulfill(json=dict(focus=focus,member=self.member,week=WEEK,topic_id=topic))
        if url.path=='/api/drafts/item':
            return route.fulfill(json=next(d for d in self.drafts if d['id']==int(parse_qs(url.query)['id'][0])))
        if url.path=='/api/business-records':
            return route.fulfill(json=dict(records=[],agenda=dict(week=WEEK,items=dict(pending=[dict(post_id='118',title='A')]))))
        return route.fulfill(json=dict(drafts=self.drafts,records=[],items=[],agenda=[]))

    def tearDown(self):
        self.assertFalse(self.errors)

    def test_select_exact_draft_with_duplicate_topic_and_status_breakdown(self):
        p=self.p
        self.assertIn('同意措辞', p.inner_text('.ct-line'))
        self.assertIn('超期自动已阅 B', p.inner_text('.ct-line'))
        p.click('.ct-line')
        p.wait_for_function('reviewDocument?.id===9')
        self.assertEqual(p.evaluate('reviewEditor().value'), 'Text 9')

    def test_disappeared_draft_does_not_open_first(self):
        self.drafts.pop()
        self.p.click('.ct-line')
        self.p.wait_for_function("document.querySelector('#toast').textContent.includes('移出')")
        self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')

    def test_waiting_link_opens_matching_detail_with_evidence_and_unknown_amount(self):
        p=self.p
        p.get_by_text('等待他人',exact=False).first.click()
        self.assertIn('仅留言',p.inner_text('.ct-line'))
        self.assertEqual(p.locator('.ct-line img').count(),0)
        p.evaluate("""() => {renderMeetingOpinions=()=>{}; loadMeetingItems=()=>{}; loadForumWeekly=()=>{};}""")
        p.click('.ct-line')
        p.locator('.ct-focus dd').first.wait_for()
        self.assertIn('待核对',p.inner_text('.ct-focus'))
        self.assertTrue(p.get_attribute('.ct-focus a','href').endswith('/118/4'))

    def test_no_navigation_after_delayed_queue_and_view_switch(self):
        p=self.p
        p.evaluate("""() => {
            const call=api;
            api=(path,...args)=>path.includes('drafts?work')?
                new Promise(res=>window.resumeQueue=()=>res(call(path,...args))):call(path,...args);
        }""")
        p.evaluate("""async () => {
            const pending=document.querySelector('.ct-line').onclick();
            switchView('board');
            resumeQueue();
            await pending;
        }""")
        self.assertEqual(p.evaluate("reviewQueues.pending.length"),0)
        self.assertIsNone(p.evaluate('reviewDocument'))
        self.assertEqual(p.evaluate("document.querySelector('.view.active').id"),'view-board')

    def test_stale_detail_cannot_replace_new_card(self):
        p=self.p
        p.evaluate("""async () => {
          const original=api;
          let resume;
          api=(path)=>path.endsWith('101')?new Promise(r=>resume=r):original(path);
          const body=miDetailBody;
          body.dataset.topic='101';
          const prev=CommitteeTasks.focus(body,'101','2026-12-23');
          body.replaceChildren();body.dataset.topic='118';
          await CommitteeTasks.focus(body,'118','2026-12-23');
          resume({member:'xingtianchunyan',topic_id:'101',week:'2026-12-23',focus:{scene:'OLD'}});
          await prev;
        }""")
        self.assertNotIn('OLD',p.text_content('#miDetailBody'))
        self.assertIn('测试材料',p.text_content('#miDetailBody'))

    def test_new_account_and_guest_cannot_read_old_tasks(self):
        p=self.p
        self.member='hanssen'
        p.evaluate('CommitteeTasks.refresh()')
        self.assertNotIn('未审',p.text_content('#committeeTasks'))
        self.assertIn('身份已变化',p.text_content('#committeeTasks'))
        count=len(self.urls)
        p.evaluate("()=>{state.session.role='guest';return CommitteeTasks.refresh()}")
        self.assertEqual(len(self.urls),count)
        self.assertTrue(p.is_hidden('#committeeTasks'))

    def test_opt_in_uses_machine_fields_and_reply_number(self):
        p = self.p
        p.evaluate("""async () => {
          const call=api;
          window.paths=[];
          api=async (path,...args)=>{
            paths.push(path);
            const data=await call(path,...args);
            if (data.tasks) {
              data.contract='v1'; data.is_liaison=true;
              Object.assign(data.tasks.review[0], {number:81,reply_number:4});
            }
            if (data.focus) {
              data.contract='v1'; data.focus.code='acceptance';
              data.focus.scene='阶段性交付';
            }
            return data;
          };
          await CommitteeTasks.refresh();
          miDetailBody.dataset.topic='118';
          await CommitteeTasks.focus(miDetailBody,'118','2026-12-23');
        }""")
        self.assertEqual(p.evaluate("paths"), ["/api/committee-tasks?contract=v1",
                                             "/api/committee-tasks/detail?contract=v1&topic_id=118"])
        self.assertIn("回复 4", p.inner_text(".ct-line"))
        self.assertNotIn("回复 81", p.inner_text(".ct-line"))
        self.assertTrue(p.locator(".ct-focus details").evaluate("el=>el.open"))
        self.assertIn("联络员总览", p.inner_text("#committeeTasks"))

    def test_unknown_wire_version_is_not_legacy(self):
        self.p.evaluate("""async () => {
          const call=api;
          api=async (path,...args)=>({...await call(path,...args),contract:'v9'});
          await CommitteeTasks.refresh();
        }""")
        self.assertEqual(self.p.locator(".ct-line").count(), 0)
        self.assertIn("版本不兼容", self.p.inner_text("#committeeTasks"))

    def show_task(self, row, group='followup'):
        tasks = {g: [] for g in ('vote', 'review', 'waiting', 'followup', 'reviewed')}
        tasks[group] = [row]
        self.responses['/api/committee-tasks'] = dict(contract='v1', tasks=tasks, member=self.member,
                                                      can_vote=False, is_liaison=True, week=WEEK)
        self.p.evaluate('CommitteeTasks.refresh()')
        self.p.get_by_text({'review':'待我核稿', 'followup':'联络员跟进'}[group], exact=False).first.click()
        self.urls.clear()

    def minutes_fixture(self):
        for name in ('minutes_table.js', 'weekly_minutes.js'):
            self.p.add_script_tag(content=(ROOT / name).read_text(encoding='utf8'))
        owner = '2026-12-16'
        def entry(week, number):
            return dict(project='Same title', topic_id='118', round=str(number),
                        key=json.dumps([week, 'topic', '118', str(number)], separators=(',', ':')),
                        status='暂缓', phase='pre_review', source='pending', selectable=False)
        row = entry(owner, 2)
        target = dict(type='minutes', topic_id='118', week=owner, round_number=2, key=row['key'])
        self.responses['/api/business-records'] = dict(
            meetings=[], records=[], weeks=[
                dict(week=WEEK, meeting_ids=[], rows=[entry(WEEK, 2)]),
                dict(week=owner, meeting_ids=[], rows=[entry(owner, 1), row])])
        self.show_task(dict(topic_id='118', kind='vote', week=owner, title='Same title',
                            round_number=2, target=target, followup_kind='minutes'))
        return row

    def test_exact_minutes_week_and_row_under_duplicate_titles(self):
        row = self.minutes_fixture()
        self.p.evaluate("document.querySelector('.ct-line').onclick()")
        self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-meetings')
        self.assertEqual(self.p.evaluate('SparkMinutes.currentWeek().week'), '2026-12-16')
        self.assertEqual(self.p.locator('#weeklyTable .wm-row.is-open').get_attribute('data-key'), row['key'])
        self.assertEqual(self.p.locator('#weeklyTable input:checked').count(), 0)
        self.assertEqual(self.urls, ['/api/business-records'])

    def test_changed_minutes_do_not_fall_back_to_first_row(self):
        row = self.minutes_fixture()
        for field, changed in [('round', '3'), ('topic_id', '119'), ('past_round', True), ('key', 'other')]:
            original = row.get(field)
            row[field] = changed
            self.p.evaluate("document.querySelector('.ct-line').onclick()")
            self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')
            self.assertIn('更新待办', self.p.inner_text('#toast'))
            row[field] = original

    def test_project_revalidates_round_and_uses_one_detail_without_sync(self):
        self.p.evaluate("() => {renderMeetingOpinions=()=>{};}")
        self.show_task(dict(kind='vote', topic_id='118', week=WEEK, round_number=2, title='A',
                            target=dict(type='project', topic_id='118', week=WEEK, round_number=2)))
        path = '/api/committee-tasks/detail'
        self.responses[path] = dict(contract='v1', member=self.member, week=WEEK, topic_id='118',
                                    round_number=3, focus=dict(code='proposal', scene='新案', items=[]))
        self.p.evaluate("document.querySelector('.ct-line').onclick()")
        self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')
        self.assertIn('更新待办', self.p.inner_text('#toast'))
        self.responses[path]['round_number'] = 2
        self.urls.clear()
        self.p.evaluate("document.querySelector('.ct-line').onclick()")
        self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-meeting-items')
        self.assertIn('新案', self.p.text_content('.ct-focus'))
        self.assertCountEqual(self.urls, ['/api/business-records', '/api/committee-tasks/detail'])

    def payment_fixture(self):
        target = dict(topic_id='118', week=WEEK, round_number=2)
        focus = dict(matters=[dict(kind='payment', floor=f, status='open', review_reply_floor=r)
                              for f, r in [(7, 8), (11, None)]])
        row = dict(**target, kind='vote', title='A', followup_kind='payment', missing=[],
                   target=dict(type='project', **target), focus=focus)
        items = [dict(floor=12, summary='另一个事项', matters=dict(change='open')),
                 dict(floor=11, summary='另一次请款', matters=dict(payment='open'), review_reply_floor=None),
                 dict(floor=7, summary='<img src=x>', matters=dict(review='handled', payment='open'),
                      review_reply_floor=8),
                 dict(floor=5, summary='已处理', matters=dict(payment='handled'))]
        detail = dict(**target, contract='v1', member=self.member, is_liaison=True, closed=True, archived=False,
                      execution=dict(request_floor=12, payment_requested=False, review_items=items))
        self.responses['/api/committee-tasks/detail'] = detail
        return row, detail

    def test_closed_payment_shows_all_open_floors_without_loading_a_ballot(self):
        row, _ = self.payment_fixture()
        self.show_task(row)
        requests = []
        self.p.on('request', lambda req: requests.append((req.method, urlsplit(req.url).path)))
        self.p.evaluate("document.querySelector('.ct-line').onclick()")
        self.assertEqual(requests, [('GET', '/api/committee-tasks/detail')])
        self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')
        panel = self.p.locator('.ct-payment')
        self.assertIn('只读', panel.inner_text())
        self.assertIn('<img src=x>', panel.inner_text())
        self.assertNotIn('另一个事项', panel.inner_text())
        self.assertEqual(panel.locator('img,input,textarea,form').count(), 0)
        self.assertEqual(panel.locator('a').evaluate_all("links=>links.map(a=>new URL(a.href).pathname)"),
                         ['/t/118/11', '/t/118/7', '/t/118/8'])
        panel.locator('button').click()
        self.assertEqual(panel.count(), 0)

    def test_closed_payment_rejects_changed_identity_round_and_requests(self):
        row, detail = self.payment_fixture()
        self.show_task(row)
        items = detail['execution']['review_items']
        variants = [dict(member='another'), dict(is_liaison=False), dict(closed=False), dict(archived=True),
                    dict(topic_id='119'), dict(week='2026-12-16'), dict(round_number=3), dict(execution=None)]
        for changed in [dict(floor=9), dict(review_reply_floor=10), dict(matters=dict(payment='handled'))]:
            variants.append(dict(execution=dict(review_items=[items[1], dict(items[2], **changed)])))
        variants.append(dict(execution=dict(review_items=items+[dict(floor=14, matters=dict(payment='open'))])))
        self.p.evaluate("document.querySelector('.ct-line').onclick()")
        self.assertEqual(self.p.locator('.ct-payment').count(), 1)
        for changed in variants:
            with self.subTest(changed=changed):
                self.responses['/api/committee-tasks/detail'] = dict(detail, **changed)
                self.p.evaluate("""async () => {
                  document.getElementById('toast').textContent='';
                  await document.querySelector('.ct-line').onclick();
                }""")
                self.assertIn('更新待办', self.p.inner_text('#toast'))
                self.assertEqual(self.p.locator('.ct-payment').count(), 0)
                self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')
        self.assertEqual(set(self.urls), {'/api/committee-tasks/detail'})

    def test_closed_project_requires_a_liaison_payment_followup_without_missing_votes(self):
        row, _ = self.payment_fixture()
        for changed in [dict(missing=['A']), dict(followup_kind='applicant')]:
            self.show_task(dict(row, **changed))
            self.p.evaluate("document.querySelector('.ct-line').onclick()")
            self.assertEqual(self.p.locator('.ct-payment').count(), 0)
            self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')
            self.assertIn('更新待办', self.p.inner_text('#toast'))
        self.responses['/api/committee-tasks']['is_liaison'] = False
        self.responses['/api/committee-tasks']['tasks']['followup'] = [row]
        self.p.evaluate('CommitteeTasks.refresh()')
        self.assertEqual(self.p.locator('.ct-line').count(), 0)
        self.assertNotIn('联络员跟进', self.p.inner_text('#committeeTasks'))

    def test_unknown_or_cross_topic_target_cannot_navigate(self):
        for target in [dict(type='draft', topic_id='119', draft_id=9),
                       dict(type='draft', topic_id='118', draft_id=2),
                       dict(type='unknown', topic_id='118', draft_id=9)]:
            self.show_task(dict(kind='review', topic_id='118', draft_id=9, target=target), 'review')
            self.p.evaluate("document.querySelector('.ct-line').onclick()")
            self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')
            self.assertEqual(self.urls, [])

    def test_same_talk_account_does_not_authorize_stale_signer_or_login(self):
        self.p.evaluate("""async () => {
          state.session.draft_identity={account:'signer_A'};
          await CommitteeTasks.refresh();
          const call=api;
          api=(path,...args)=>path.includes('drafts?work')?
            new Promise(res=>window.resumeQueue=()=>res(call(path,...args))):call(path,...args);
          const pending=document.querySelector('.ct-line').onclick();
          state.session.draft_identity.account='signer_B';
          resumeQueue();
          await pending;
        }""")
        self.assertEqual(self.p.evaluate("reviewQueues.pending.length"), 0)
        self.assertEqual(self.p.evaluate("document.querySelector('.view.active').id"), 'view-overview')
        self.p.evaluate("CommitteeTasks.refresh()")
        self.urls.clear()
        self.p.evaluate("""async () => {
          state.session.username='another';
          await document.querySelector('.ct-line').onclick();
        }""")
        self.assertEqual(self.urls, [])
        self.assertIn('身份已变化', self.p.inner_text('#toast'))

    def draft_target(self, expected_round):
        self.show_task(dict(kind='review', topic_id='118', draft_id=9, week=WEEK, reply_number=9,
                            review_round_number=expected_round, target=dict(type='draft', topic_id='118', draft_id=9)),
                       'review')

    def test_v1_reply_sequence_and_review_round_are_independent(self):
        self.draft_target(1)
        self.p.evaluate("document.querySelector('.ct-line').onclick()")
        self.assertEqual(self.p.evaluate("[reviewDocument.id,reviewDocument.round_number]"), [9, 1])
        self.assertEqual(self.p.evaluate('reviewEditor().value'), 'Text 9')

    def test_v1_advanced_review_round_never_opens_other_draft(self):
        self.draft_target(2)
        self.p.evaluate("document.querySelector('.ct-line').onclick()")
        self.assertIsNone(self.p.evaluate('reviewDocument'))
        self.assertIn('核稿轮次已变化', self.p.text_content('#reviewEditStatus'))

    def test_v1_late_draft_text_is_discarded_when_local_identity_changes(self):
        self.draft_target(1)
        self.p.evaluate("""() => {
          const call=api;
          api=(path,...args)=>path.includes('/drafts/item')?
            new Promise(res=>window.showLateDraft=()=>res(call(path,...args))):call(path,...args);
          window.draftNavigation=document.querySelector('.ct-line').onclick();
        }""")
        self.p.wait_for_function("typeof window.showLateDraft==='function'")
        self.p.evaluate("""async () => {
          state.session.username='another';
          showLateDraft();
          await draftNavigation;
        }""")
        self.assertIsNone(self.p.evaluate('reviewDocument'))
        self.assertEqual(self.p.evaluate('reviewEditor().value'), '')
