import json, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
READINESS = ROOT / 'deploy/readiness'

class IsolatedValidationTests(unittest.TestCase):
    def test_plan_sha_and_result_status(self):
        result_file = READINESS / 'batch-11-9-isolated-validation-result.json'
        self.assertTrue(result_file.exists())
        data = json.loads(result_file.read_text())
        self.assertEqual(data['plan_sha256'], '298bdc2c8be2eaff4951b97d50f20faa5baac816202a956195d3297eba637d28')
        self.assertEqual(data['status'], 'ISOLATED_VALIDATION_COMPLETED_SUCCESSFULLY')
        self.assertLessEqual(data['cumulative_elapsed_seconds'], 1200.0)
        self.assertTrue(data['all_input_pins_verified'])
        self.assertFalse(data['network_downloads'])
        self.assertTrue(data['duplicate_downloads_prevented'])
        self.assertTrue(data['inert_staging_completed'])
        self.assertTrue(data['sandbox_confinement']['pull_never_enforced'])
        self.assertTrue(data['sandbox_confinement']['network_denial_enforced'])
        self.assertEqual(data['sandbox_confinement']['nonroot_user_enforced'], '1000:1000')
        self.assertEqual(data['sandbox_confinement']['capabilities_dropped'], '0000000000000000')
        self.assertTrue(data['sandbox_confinement']['no_new_privileges_enforced'])
        self.assertTrue(data['sandbox_confinement']['read_only_rootfs_enforced'])
        self.assertTrue(data['sandbox_confinement']['private_workspace_tmpfs_enforced'])
        self.assertTrue(data['sandbox_confinement']['no_host_credentials_or_sockets_mounted'])
        self.assertTrue(data['cargo_solver_validations']['redisjson']['resolved'])
        self.assertTrue(data['cargo_solver_validations']['redisearch']['resolved'])
        self.assertTrue(data['abseil_security_regression_tests']['absl_raw_hash_set_test']['passed'])
        self.assertTrue(data['abseil_security_regression_tests']['absl_flat_hash_map_test']['passed'])
        self.assertTrue(data['abseil_security_regression_tests']['absl_node_hash_map_test']['passed'])
        self.assertTrue(data['abseil_security_regression_tests']['absl_flat_hash_set_test']['passed'])
        self.assertTrue(data['abseil_security_regression_tests']['absl_node_hash_set_test']['passed'])
        self.assertTrue(data['abseil_security_regression_tests']['standalone_capacity_overflow_boundary_test']['passed'])
        self.assertTrue(data['all_four_modules_preserved'])
        self.assertTrue(data['agpl_obligations_preserved'])
        self.assertEqual(data['mandatory_security_gates'], 'unchanged')
        self.assertFalse(data['solo_policy_active'])

if __name__ == '__main__':
    unittest.main()
