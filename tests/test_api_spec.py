import unittest

from airthumb.api_spec import (
    OPERATIONS,
    SCHEMAS,
    help_index,
    help_topic,
    openapi_document,
)


class APISpecTests(unittest.TestCase):
    def test_help_index_exposes_operations_and_types(self):
        help_result = help_index()

        self.assertEqual(len(OPERATIONS), help_result["operationCount"])
        self.assertEqual(len(SCHEMAS), help_result["schemaCount"])
        self.assertIn("Observation", help_result["types"])
        self.assertIn("actions", {item["id"] for item in help_result["operations"]})

    def test_help_topics_are_case_insensitive(self):
        action = help_topic("ACTIons")
        observation = help_topic("observation")

        self.assertEqual("operation", action["kind"])
        self.assertEqual("ActionsRequest", action["requestSchema"])
        self.assertEqual("type", observation["kind"])
        self.assertIn("schema", observation)
        self.assertIn("Point", observation["components"]["schemas"])

    def test_openapi_references_component_schemas(self):
        document = openapi_document()

        self.assertEqual("3.1.0", document["openapi"])
        self.assertIn("/v1/observe", document["paths"])
        self.assertEqual(
            "ActionsRequest",
            document["paths"]["/v1/actions"]["post"]["requestBody"]["content"][
                "application/json"
            ]["schema"]["$ref"].rsplit("/", 1)[-1],
        )
        self.assertIn("Observation", document["components"]["schemas"])

    def test_every_named_request_and_response_type_exists(self):
        for operation in OPERATIONS:
            request_type = operation.get("requestSchema")
            if request_type:
                self.assertIn(request_type, SCHEMAS, operation["id"])
            response_type = operation["responseSchema"]
            if (
                response_type not in {"object", "OpenAPI"}
                and not response_type.startswith("binary:")
            ):
                self.assertIn(response_type, SCHEMAS, operation["id"])


if __name__ == "__main__":
    unittest.main()
