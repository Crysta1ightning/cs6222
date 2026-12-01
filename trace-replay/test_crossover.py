import copy
import unittest
from crossover import cells, values, validate_episode
from characterize_agents import span_union, quantiles


class CrossoverTests(unittest.TestCase):
    def test_parallel_tools_are_not_double_counted(self):
        self.assertEqual(span_union([(0,4),(1,3),(3,7),(10,12)]),9)
        self.assertEqual(span_union([]),0)

    def test_proxy_distribution_uses_sessions(self):
        self.assertEqual(quantiles([0,1,2])['median'],1)
        self.assertEqual(quantiles([.9])['p25'],.9)

    def test_grid_extension_retains_prior_cell_identity(self):
        old=cells([0,.5,.95],[.125,.5,2],'full')
        extended=cells([0,.25,.5,.95],[.125,.25,.5,2],'full')
        self.assertTrue({x['key'] for x in old}<={x['key'] for x in extended})
        self.assertEqual(len(old),9)
        self.assertEqual(len(cells([0,.5,.95],[.125,.5,2],'anchors')),5)

    def test_nonfinite_axes_rejected(self):
        for axis in ['0,nan','0,inf']:
            with self.assertRaises(ValueError):values(axis)

    def valid(self):
        return dict(status='complete',worker_full_validation=True,worker_reaped=True,cpu=dict(rounds=4,sample_valid=True,start_ns=20,end_ns=30),
            calibration=dict(rounds=4),tool_start_ack=dict(ack_monotonic_ns=19),tool_end_ack=dict(ack_monotonic_ns=31),
            start_ns=1,service_end_ns=40,settled_end_ns=42,
            controller_final=dict(active_tool_ids=[],pending_ops=0,in_flight_batches=0),
            requests=[dict(label='A',cached_tokens=0),dict(label='B',cached_tokens=0),dict(label='probe')],
            transfer_counter_deltas=dict(backup=1,restore=0))

    def test_unvalidated_work_cannot_be_plotted_or_resumed(self):
        d=self.valid();validate_episode(d);d['worker_full_validation']=False
        with self.assertRaises(ValueError):validate_episode(d)

    def test_less_cpu_work_cannot_count_as_speedup(self):
        d=self.valid();d['cpu']['rounds']=3
        with self.assertRaises(ValueError):validate_episode(d)

    def test_late_drain_and_cold_state_are_enforced(self):
        d=self.valid();d['controller_final']['pending_ops']=1
        with self.assertRaises(ValueError):validate_episode(d)
        d=self.valid();d['requests'][1]['cached_tokens']=1
        with self.assertRaises(ValueError):validate_episode(d)

    def test_acknowledged_activity_must_cover_all_work(self):
        d=self.valid();d['tool_end_ack']['ack_monotonic_ns']=29
        with self.assertRaises(ValueError):validate_episode(d)


if __name__=='__main__':unittest.main()
