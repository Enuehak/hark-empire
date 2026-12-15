"""Offline boundary tests for patch_guard.has_test_assertion."""

import ast
import textwrap

import patch_guard as guard


def _tree(source):
    return ast.parse(textwrap.dedent(source))


def test_top_level_test_assert_with_named_value_counts():
    tree = _tree(
        """
        def test_expected_value():
            actual = 3
            assert actual == 3
        """
    )
    assert guard.has_test_assertion(tree) is True


def test_test_case_class_method_with_unittest_assertion_counts():
    tree = _tree(
        """
        class TestFeature:
            def test_result(self):
                self.assertEqual(actual, expected)
        """
    )
    assert guard.has_test_assertion(tree) is True


def test_pytest_raises_call_inside_test_counts():
    tree = _tree(
        """
        def test_invalid_value_raises():
            with pytest.raises(ValueError):
                parse_value("bad")
        """
    )
    assert guard.has_test_assertion(tree) is True


def test_assertions_outside_test_cases_do_not_count():
    tree = _tree(
        """
        assert module_value

        def helper():
            assert helper_value

        class Example:
            def test_method(self):
                assert class_value
        """
    )
    assert guard.has_test_assertion(tree) is False


def test_function_name_must_have_test_prefix():
    tree = _tree(
        """
        def verify_result():
            assert result
        """
    )
    assert guard.has_test_assertion(tree) is False


def test_non_test_class_methods_are_not_scanned():
    tree = _tree(
        """
        class Example:
            def test_result(self):
                assert result
        """
    )
    assert guard.has_test_assertion(tree) is False


def test_constant_only_assertion_is_not_a_meaningful_test_assertion():
    tree = _tree(
        """
        def test_constant_expression():
            assert 1 == 1
        """
    )
    assert guard.has_test_assertion(tree) is False
