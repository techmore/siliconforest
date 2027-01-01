"""Plan the fork target without changing the hash-pinned J293 lab implementation."""
import json
from lab import ROOT, hardware_plan, read_json


def plan():
    config = read_json(ROOT / 'config/j314s.json')
    result = hardware_plan(config)
    result['attended_recovery'] = config['attended_recovery']
    result['target'] = config['roles']['target']
    result['reasons'].append('Release loader requires T8103. No verified J314s boot packet.')
    return result


if __name__ == '__main__':
    print(json.dumps(plan(), indent=2))
