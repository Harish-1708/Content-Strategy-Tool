"""ANSWERS K CHECK (31 Dec 2026): the developer's reviewed debug cleaner read an escaped quote (\\") as the end of a string, so an account object
was cut short (a suggested name stayed in the saved page) or ran into the next object (a post's creator was hidden too). Names are made up."""
from contentintel import debug_scrub as DS


def test_c1_a_suggested_account_after_a_bio_with_an_escaped_quote_and_a_brace_is_found():
    page = '{"user":{"biography":"5\\" tall }","username":"made_up_one","full_name":"Made Up One"},"social_context":"Suggested for you"}'
    assert set(DS.shown_accounts(page)) == {"made_up_one", "Made Up One"}


def test_c1_an_escaped_quote_does_not_carry_the_reader_into_the_next_object_so_a_post_creator_stays():
    page = ('{"user":{"biography":"5\\" tall","username":"made_up_two"},"social_context":"Suggested for you"},'
            '{"node":{"owner":{"username":"post_creator_x"}},"caption":"a post"}')
    assert DS.shown_accounts(page) == ["made_up_two"]


def test_c2_a_brace_inside_a_string_between_the_label_and_its_account_does_not_hide_the_label():
    page = ('{"items":[{"social_context":"Suggested for you","note":"likes {cats}","user":{"username":"made_up_first"}},'
            '{"social_context":"Suggested for you","note":"closing } brace","user":{"username":"made_up_last"}}]}')
    assert set(DS.shown_accounts(page)) == {"made_up_first", "made_up_last"}


def test_c2_the_previous_cards_label_still_does_not_mark_a_post_creator():
    page = '{"items":[{"user":{"username":"made_up_sugg"},"social_context":"Suggested for you"},{"note":"x","owner":{"username":"post_creator_y"}}]}'
    assert DS.shown_accounts(page) == ["made_up_sugg"]


def test_c3_the_facebook_page_linked_to_an_account_is_redacted():
    page = ('<script>{"xdt_viewer":{"user":{"username":"made_up_viewer","linked_fb_info":{"linked_fb_page":{"name":"Made Up Page Name","id":"1"}}}},'
            '"node":{"owner":{"username":"post_creator_z"}}}</script>')
    out = DS.scrub_text(page)
    out = out[0] if isinstance(out, tuple) else out
    assert "Made Up Page Name" not in out and "made_up_viewer" not in out and "post_creator_z" in out
