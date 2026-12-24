from bot.texts import BUTTON_ACTIONS, TEXTS, lang


def test_languages_have_same_keys():
    en = TEXTS['en']
    for texts in TEXTS.values():
        assert texts.keys() == en.keys()
        assert texts['buttons'].keys() == en['buttons'].keys()
        assert texts['commands'].keys() == en['commands'].keys()


def test_button_labels_are_unique():
    assert len(BUTTON_ACTIONS) == sum(len(texts['buttons']) for texts in TEXTS.values())


def test_lang():
    assert lang('ru') == 'ru'
    assert lang('ru-RU') == 'ru'
    assert lang('en') == 'en'
    assert lang('ro') == 'ro'
    assert lang('ro-MD') == 'ro'
    assert lang('de') == 'en'
    assert lang(None) == 'en'
