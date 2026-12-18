import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from assessment.models import Card, Deck
from assessment.models import Choice, Question, Quiz
from core.models import FeatureFlag
from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db(transaction=True)
def test_make_card_from_note_selection_is_accessible_and_responsive(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(
        'assessment-browser', password='browser-pass-123', email='cards@example.test'
    )
    assign_owner_role(user)
    FeatureFlag.objects.update_or_create(
        key='flashcards', defaults={'enabled': True, 'rollout': {}}
    )
    topic = Topic.objects.create(owner=user, text='Plant biology')
    entry = Entry.objects.create(
        topic=topic,
        title='Cell walls',
        body_markdown='Plant cell walls contain cellulose and provide structure.',
    )
    deck = Deck.objects.create(owner=user, name='Biology', topic=topic)
    session = Client()
    session.force_login(user)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 1280, 'height': 900})
        context.add_cookies([
            {
                'name': 'sessionid',
                'value': session.cookies['sessionid'].value,
                'url': live_server.url,
            }
        ])
        page = context.new_page()
        page.goto(live_server.url + reverse('learning_logs:topic', args=[topic.pk]))
        page.get_by_text('Make a card from this note').click()
        page.evaluate(
            """() => {
              const node = document.querySelector('.mf-entry__body p').firstChild;
              const start = node.textContent.indexOf('cellulose');
              const range = document.createRange();
              range.setStart(node, start);
              range.setEnd(node, start + 'cellulose'.length);
              const selection = window.getSelection();
              selection.removeAllRanges();
              selection.addRange(range);
              document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
            }"""
        )
        assert page.locator('#card-front-%s' % entry.pk).input_value() == 'cellulose'
        page.locator('#card-back-%s' % entry.pk).fill('A structural carbohydrate.')
        page.get_by_role('button', name='Create card').click()
        page.wait_for_url(lambda url: f'/topics/{topic.pk}/' in str(url))

        page.goto(live_server.url + reverse('assessment:deck', args=[deck.pk]))
        for width in (320, 375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.wait_for_timeout(250)
        dark_result = axe.run(page)
        assert dark_result.violations_count == 0, dark_result.generate_report()
        context.close()
        browser.close()

    card = Card.objects.get(deck=deck, source_entry=entry)
    assert card.front_md == 'cellulose'


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db(transaction=True)
def test_review_session_keyboard_flow_and_accessibility(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user('review-browser', password='browser-pass-123')
    assign_owner_role(user)
    FeatureFlag.objects.update_or_create(key='flashcards', defaults={'enabled': True, 'rollout': {}})
    deck = Deck.objects.create(owner=user, name='Review deck')
    first_card = Card.objects.create(
        deck=deck, front_md='Question about plants?',
        back_md='Cellulose provides structure.',
    )
    Card.objects.create(
        deck=deck, front_md='What supports plant cells?',
        back_md='Cellulose provides structure.',
    )
    Card.objects.create(
        deck=deck, front_md='Which pigment captures light?',
        back_md='Chlorophyll.',
    )
    session_client = Client()
    session_client.force_login(user)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 1280, 'height': 900})
        context.add_cookies([{'name': 'sessionid', 'value': session_client.cookies['sessionid'].value, 'url': live_server.url}])
        page = context.new_page()
        review_requests = []
        page.on('request', lambda request: review_requests.append((request.method, request.url)))
        page.goto(live_server.url + reverse('assessment:review'))
        start = page.get_by_role('button', name='Start review')
        start.press('Enter')
        page.wait_for_url('**/flashcards/review/*/')
        assert page.evaluate('document.activeElement === document.body')
        page.keyboard.press('Space')
        page.get_by_text('Cellulose provides structure.').wait_for()
        assert any(method == 'GET' and 'answer=1' in url for method, url in review_requests)
        assert page.get_by_role('button', name='Again · 1 · Next 1 min').is_visible()
        assert page.get_by_role('button', name='Hard · 2 · Next 6 min').is_visible()
        assert page.get_by_role('button', name='Good · 3 · Next 10 min').is_visible()
        assert page.get_by_role('button', name='Easy · 4 · Next 2 d').is_visible()
        for width in (320, 375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        quiz_result_axe = axe_module.Axe().run(page)
        assert quiz_result_axe.violations_count == 0, quiz_result_axe.generate_report()
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.wait_for_timeout(250)
        dark_result = axe_module.Axe().run(page)
        assert dark_result.violations_count == 0, dark_result.generate_report()
        page.evaluate("document.documentElement.dataset.theme = 'light'")
        page.wait_for_timeout(1100)
        page.keyboard.press('1')
        page.get_by_text('What supports plant cells?').wait_for()
        undo = page.get_by_role('button', name='Undo last grade')
        undo.focus()
        page.keyboard.press('Enter')
        page.get_by_text('Question about plants?').wait_for()
        page.keyboard.press('Space')
        page.get_by_text('Cellulose provides structure.').wait_for()
        page.keyboard.press('2')
        page.get_by_text('What supports plant cells?').wait_for()
        page.keyboard.press('Space')
        page.get_by_text('Cellulose provides structure.').wait_for()
        page.keyboard.press('3')
        page.get_by_text('Which pigment captures light?').wait_for()
        page.keyboard.press('Space')
        page.get_by_text('Chlorophyll.').wait_for()
        page.keyboard.press('4')
        page.wait_for_url('**/summary/')
        assert any(method == 'POST' and '/grade/' in url for method, url in review_requests)
        page.get_by_role('heading', name='Review complete').wait_for()
        page.get_by_role('link', name='Back to review').focus()
        page.keyboard.press('Enter')
        page.wait_for_url('**/flashcards/review/')
        context.close()
        browser.close()
    first_card.refresh_from_db()
    assert (first_card.state, first_card.reps) == (Card.State.LEARNING, 1)
    from assessment.models import ReviewLog
    assert ReviewLog.objects.filter(card=first_card, undone_at__isnull=False).count() == 1
    assert ReviewLog.objects.filter(card=first_card, undone_at__isnull=True).count() == 1
    assert list(
        ReviewLog.objects.filter(session__owner=user, undone_at__isnull=True)
        .order_by('card_id').values_list('grade', flat=True)
    ) == ['hard', 'good', 'easy']
    assert ReviewLog.objects.filter(session__owner=user, duration_ms__gt=0).exists()


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db(transaction=True)
def test_manual_quiz_flow_confidence_and_accessibility(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user('quiz-browser', password='browser-pass-123')
    assign_owner_role(user)
    FeatureFlag.objects.update_or_create(key='quizzes', defaults={'enabled': True, 'rollout': {}})
    FeatureFlag.objects.update_or_create(key='self_assessment', defaults={'enabled': True, 'rollout': {}})
    topic = Topic.objects.create(owner=user, text='Plant biology')
    quiz = Quiz.objects.create(owner=user, title='Plant structures', topic=topic)
    mc = Question.objects.create(quiz=quiz, kind=Question.Kind.MULTIPLE_CHOICE, prompt_md='What gives a plant cell structure?', position=0)
    Choice.objects.create(question=mc, text='Cellulose', is_correct=True, position=0)
    Choice.objects.create(question=mc, text='Chlorophyll', position=1)
    Question.objects.create(quiz=quiz, kind=Question.Kind.OPEN, prompt_md='Name the cell wall material.', explanation_md='Cellulose.', position=1)
    session = Client()
    session.force_login(user)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 1280, 'height': 900})
        context.add_cookies([{'name': 'sessionid', 'value': session.cookies['sessionid'].value, 'url': live_server.url}])
        page = context.new_page()
        page.goto(live_server.url + reverse('assessment:quiz_detail', args=[quiz.pk]))
        quiz_result_axe = axe_module.Axe().run(page)
        assert quiz_result_axe.violations_count == 0, quiz_result_axe.generate_report()
        page.get_by_role('button', name='Take quiz').click()
        page.get_by_label('Cellulose').check()
        page.get_by_role('button', name='Continue').click()
        page.get_by_label('Your answer').fill('Cellulose')
        page.get_by_role('button', name='Continue').click()
        page.get_by_label('Correct', exact=True).check()
        page.get_by_role('button', name='Finish and see results').click()
        page.get_by_text('Quiz complete').wait_for()
        assert page.get_by_text('Your score: 100%').is_visible()
        for width in (320, 375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        result = axe_module.Axe().run(page)
        assert result.violations_count == 0, result.generate_report()
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.wait_for_timeout(250)
        assert axe_module.Axe().run(page).violations_count == 0
        page.goto(live_server.url + reverse('learning_logs:topic', args=[topic.pk]))
        topic_axe = axe_module.Axe().run(page)
        assert topic_axe.violations_count == 0, topic_axe.generate_report()
        for width in (320, 375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.get_by_role('radio', name='4').check()
        page.get_by_role('button', name='Save rating').click()
        page.wait_for_url(f'**/topics/{topic.pk}/')
        assert page.get_by_text('Current rating: 4 of 5').is_visible()
        context.close()
        browser.close()
