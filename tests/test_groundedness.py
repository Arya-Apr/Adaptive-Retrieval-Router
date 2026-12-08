"""The groundedness check: what it catches, and (just as important) what it is documented not to."""
from adaptive_router.groundedness import abstains, check_answer, check_claim, code_names, numbers, sentences

PAGE = ("Use the ServiceBusClient class. Call send_messages on a sender to send one message or a batch. A queue holds messages for up to 14 days "
        "by default. The maximum message size is 256 KB in the standard tier. To publish a message with Pub/Sub, a publisher creates a topic.")


def status(sentence: str, text: str = PAGE) -> str:
    return check_claim(sentence, {1: text}).status


def test_a_claim_that_matches_its_source_is_supported():
    assert status("Use the `ServiceBusClient` class and call `send_messages` to send a batch [1].") == "supported"
    assert status("A queue holds messages for up to 14 days by default [1].") == "supported"


def test_an_invented_method_name_is_caught():
    r = check_claim("Call `send_message_async` to send a message [1].", {1: PAGE})
    assert r.status == "unsupported" and r.missing_code == ["send_message_async"] and "send_message_async" in r.reason


def test_an_invented_number_is_caught_and_a_real_one_is_not():
    r = check_claim("A queue holds messages for up to 30 days by default [1].", {1: PAGE})
    assert r.status == "unsupported" and r.missing_numbers == ["30"]
    assert status("The maximum message size is 256 KB in the standard tier [1].") == "supported"


def test_a_sentence_about_something_the_page_never_mentions_is_caught():
    r = check_claim("Kubernetes autoscaling adds nodes whenever pod scheduling pressure increases cluster capacity [1].", {1: PAGE})
    assert r.status == "unsupported" and "content words" in r.reason


def test_names_match_across_snake_case_and_camel_case():
    assert status("Call `send_message` [1].", "The SendMessage action delivers a message to the specified queue.") == "supported"
    assert status("Call `list_objects_v2` [1].", "ListObjectsV2 returns some or all of the objects in a bucket.") == "supported"


def test_variables_an_answer_invents_for_an_example_are_not_required_to_exist():
    # `sender` and `message_data` are the answer's own example variables; only the called method is a claim about the docs
    assert code_names("Call `sender.send_messages(message_data)` [1].") == ["send_messages"]
    assert status("Call `sender.send_messages(message_data)` [1].") == "supported"
    assert code_names("Use `ServiceBusClient` or `client.get_queue_sender()`.") == ["ServiceBusClient", "get_queue_sender"]


def test_a_citation_that_is_not_in_the_answers_sources_is_dangling():
    r = check_claim("Use send_messages [3].", {1: PAGE})
    assert r.status == "dangling" and "[3]" in r.reason


def test_an_unavailable_source_is_unverifiable_never_supported():
    assert check_claim("Use `send_messages` [1].", {1: "   "}).status == "unverifiable"


def test_two_citations_pool_their_sources():
    sources = {1: "Use the ServiceBusClient class.", 2: "Call send_messages on a sender."}
    assert check_claim("Use `ServiceBusClient` and call `send_messages` [1][2].", sources).status == "supported"
    assert check_claim("Use `ServiceBusClient` and call `send_messages` [1].", sources).status == "unsupported"


def test_a_sentence_with_almost_no_content_is_vacuous_not_supported():
    assert check_claim("See the page [1].", {1: PAGE}).status == "vacuous"


def test_answer_level_report():
    answer = ("To send a message, use the `ServiceBusClient` class [1]. Call `send_messages` for a batch [1]. A queue keeps messages for 30 days [1]. "
              "Premium tier unlocks geo-disaster recovery for namespaces everywhere. What else?")
    rep = check_answer(answer, {1: PAGE, 2: "unused"})
    assert [c.status for c in rep.claims] == ["supported", "supported", "unsupported"]
    assert rep.supported_rate == 2 / 3 and rep.fully_supported is False
    assert rep.uncited == ["Premium tier unlocks geo-disaster recovery for namespaces everywhere."]  # the question is not a claim
    assert rep.unused_citations == [2]
    d = rep.as_dict()
    assert d["unsupported_claims"][0]["reason"].startswith("number not in the cited source: 30")


def test_an_answer_with_no_checkable_claims_has_no_rate():
    rep = check_answer("The pages do not answer the question.", {1: PAGE})
    assert rep.checked == 0 and rep.supported_rate is None and rep.fully_supported is None and rep.uncited == []  # an honest "no" is not a claim


def test_honest_refusals_are_not_counted_as_uncited_claims():
    assert check_answer("I could not find anything about that in the documentation.", {1: PAGE}).uncited == []


def test_sentence_splitting_keeps_markers_with_their_sentence():
    assert sentences("Use the client [1]. Then send [2].\n- Bullet one [1]") == ["Use the client [1].", "Then send [2].", "Bullet one [1]"]
    assert numbers("5 PiB, 1,000 items, v2.5 and 3.14") == {"5", "1000", "3.14"}  # v2.5 is a version token, not a standalone number


def test_documented_limit_a_reversed_meaning_with_the_same_words_still_passes():
    """The check cannot read meaning. This test exists so the limit stays written down."""
    assert status("A queue never holds messages for up to 14 days by default [1].") == "supported"


def test_abstention_is_judged_on_the_whole_answer():
    assert abstains("I could not find anything about that in the documentation.")
    assert abstains("The Azure Quantum Toaster Service is not mentioned in the provided documentation, and there is no information on how to configure it.")
    assert abstains("None of the provided candidates relate to this question. The pages cover Blob Storage [1].")
    real = ("The Azure equivalent of AWS SQS is Azure Queue Storage. According to page [1], AWS Transform converts Azure Queue Storage to Amazon SQS. "
            "Page [2] also confirms that Azure provides a similar service, though it does not explicitly name it. Page [3] does not address this directly. "
            "Azure Service Bus is the richer option.")
    assert not abstains(real)  # passing remarks about a page are not a refusal
    assert not abstains("") and not abstains("Use the `send_messages` method [1].")


def test_a_refusal_phrased_as_the_page_not_mentioning_it_counts():
    assert abstains("The provided page does not mention the cost of Hologram Storage per terabyte. It focuses on thread configuration.")
