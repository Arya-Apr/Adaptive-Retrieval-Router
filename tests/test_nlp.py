from types import SimpleNamespace

import pytest

from adaptive_router.nlp import adjust_gate, clean, correct_typos, rank_learn_results, understand

FAILING_QUERY = "I want to learn about Azure AI, which document should I refer first?"


def test_the_query_that_caused_a_500_is_understood_as_a_learning_question_about_azure_ai():
    u = understand(FAILING_QUERY)
    assert u.intent == "learn" and u.topics == ["Azure AI"]
    assert u.search_query == "Azure AI documentation overview get started"  # the chatter is gone, the intent words are kept
    assert "ONE document" in u.answer_hint and "forum" in u.answer_hint


@pytest.mark.parametrize("query,intent", [
    ("Download a blob to a stream", "lookup"),
    ("What are the latest Azure storage redundancy options?", "latest"),
    ("Compare the Python SDK's credential classes with current Azure authentication guidance", "compare"),
    ("why does upload_blob raise ResourceExistsError???", "troubleshoot"),
    ("What does BlobServiceClient.get_container_client return?", "reference"),
    ("where do I start with Azure Machine Learning", "learn"),
    ("how do i uplaod a blob to azure storage", "howto"),
    ("hey, how is it going?", "chitchat"), ("Thanks!", "chitchat"), ("hello there. help", "chitchat"),
])
def test_intents(query, intent):
    assert understand(query).intent == intent


def test_specific_service_wins_over_the_generic_one():
    assert understand("learn about Azure AI Search").topics == ["Azure AI Search"]
    assert understand("Azure OpenAI quickstart").topics == ["Azure OpenAI"]


def test_symbols_are_extracted():
    assert understand("why does upload_blob raise ResourceExistsError").symbols == ["upload_blob", "ResourceExistsError"]


def test_typos_in_azure_vocabulary_are_repaired_but_ordinary_words_are_left_alone():
    fixed, fixes = correct_typos("how do I upload a file to azure stoarge")
    assert fixed.endswith("azure storage") and fixes == [{"from": "stoarge", "to": "storage"}]
    assert correct_typos("the quick brown fox jumps over lazy dogs")[1] == []
    assert correct_typos("Storage")[1] == []  # already correct: untouched


def test_clean_collapses_whitespace_punctuation_and_zero_width_characters():
    assert clean("  why\u200b   does\n it   fail???  ") == "why does it fail?"


@pytest.mark.parametrize("junk", ["", "   ", "x", "?!", "\n\t", "a" * 5000, "日本語のテキスト", "'; DROP TABLE users; --", "💥" * 50, None])
def test_understand_never_raises_on_odd_input(junk):
    u = understand(junk)
    assert u.intent in ("chitchat", "learn", "compare", "troubleshoot", "latest", "howto", "reference", "lookup")


# ---- routing safety net --------------------------------------------------------------------------------------------------
def test_a_real_question_can_never_fall_through_to_small_talk():
    sel, note = adjust_gate([], [], understand(FAILING_QUERY))
    assert sel == ["live"] and "routed to live" in note
    assert adjust_gate([], [], understand("why does upload_blob raise ResourceExistsError"))[0] == ["live"]  # has a symbol but a troubleshooting intent
    assert adjust_gate([], [], understand("What does BlobServiceClient.get_container_client return?"))[0] == ["sdk"]


def test_genuine_small_talk_is_left_alone():
    assert adjust_gate([], [], understand("hey, how is it going?")) == ([], "")


def test_a_learning_question_always_reaches_the_live_docs_expert():
    sel, note = adjust_gate(["sdk"], ["sdk"], understand(FAILING_QUERY))
    assert sel == ["sdk", "live"] and "live-docs" in note
    assert adjust_gate(["live"], ["live"], understand(FAILING_QUERY)) == (["live"], "")  # nothing to change
    assert adjust_gate(["synthesis"], ["sdk", "live", "synthesis"], understand(FAILING_QUERY))[1] == ""


# ---- source ranking ---------------------------------------------------------------------------------------------------
def hit(title, url):
    return SimpleNamespace(title=title, url=url)


def test_learning_questions_rank_official_overviews_above_forum_threads():
    hits = [hit("what are the top applications from Azure AI Services?", "https://learn.microsoft.com/en-us/answers/questions/123/x"),
            hit("Azure AI Foundry documentation", "https://learn.microsoft.com/en-us/azure/ai-foundry/"),
            hit("Introduction to Azure AI services", "https://learn.microsoft.com/en-us/training/modules/intro-azure-ai/")]
    ranked = rank_learn_results(hits, "learn")
    assert [h.url.split("/")[4] for h in ranked] == ["training", "azure", "answers"]
    assert rank_learn_results(hits, "lookup") == hits  # other intents keep the search engine's order


def test_the_typo_corrector_never_alters_a_real_service_or_concept_name():
    """Regression: "Manager" was repaired to "managed", so "AWS Secrets Manager" stopped being recognised."""
    from adaptive_router.providers import CONCEPTS, SERVICES
    names = {name for _, name, _ in SERVICES} | {label for c in CONCEPTS for label in [c["label"]]} | {s for c in CONCEPTS for s in c["services"].values()}
    changed = {n: correct_typos(n)[1] for n in names if correct_typos(n)[1]}
    assert changed == {}
    assert understand("How do I rotate a secret in AWS Secrets Manager?").topics == ["AWS Secrets Manager"]
    assert understand("How do I read a secret from Secret Manager on Google Cloud?").topics == ["Secret Manager"]
