"""Cloud Cost Optimization Agent entry point."""

import asyncio
import json
import logging
import argparse
from datetime import datetime
from typing import Dict, Any, Optional

import structlog
from agents import OrchestratorAgent


def setup_logging(level: str = "INFO") -> None:
    """Setup structured logging."""
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.processors.JSONRenderer()
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    
    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(message)s"
    )


class CloudCostOptimizationAgent:
    """Main Cloud Cost Optimization Agent with ADK-inspired architecture."""
    
    def __init__(
        self,
        project_id: Optional[str] = None,
        location: str = "us-central1",
        simulation_mode: bool = True,
        memory_path: str = "./memory"
    ):
        self.logger = structlog.get_logger().bind(component="main_agent")
        self.simulation_mode = simulation_mode
        
        # Initialize orchestrator (which manages all other agents)
        self.orchestrator = OrchestratorAgent(
            project_id=project_id,
            location=location,
            memory_path=memory_path
        )
        
        # Set simulation mode for executor
        self.orchestrator.executor_agent.simulation_mode = simulation_mode
        
        self.logger.info("Cloud Cost Optimization Agent initialized", 
                        simulation_mode=simulation_mode, 
                        memory_path=memory_path)
    
    async def start(self) -> None:
        """Start the agent system."""
        self.logger.info("Starting Cloud Cost Optimization Agent")
        
        try:
            # Start continuous orchestration
            await self.orchestrator.start_continuous_orchestration()
            
            # Start monitoring
            await self.orchestrator.monitor_agent.start_continuous_monitoring()
            
            self.logger.info("Agent system started successfully")
            
        except Exception as e:
            self.logger.error("Failed to start agent system", error=str(e))
            raise
    
    async def stop(self) -> None:
        """Stop the agent system."""
        self.logger.info("Stopping Cloud Cost Optimization Agent")
        
        try:
            await self.orchestrator.stop_orchestration()
            self.logger.info("Agent system stopped successfully")
        except Exception as e:
            self.logger.error("Error stopping agent system", error=str(e))
    
    async def run_single_optimization(self) -> Dict[str, Any]:
        """Run a single optimization cycle."""
        self.logger.info("Running single optimization cycle")
        
        try:
            # Execute daily optimization workflow
            result = await self.orchestrator.trigger_workflow("daily_optimization")
            
            self.logger.info("Single optimization completed", 
                           savings=result.get("total_potential_savings", 0),
                           actions_executed=result.get("actions_executed", 0))
            
            return result
            
        except Exception as e:
            self.logger.error("Single optimization failed", error=str(e))
            return {"error": str(e)}
    
    async def run_monitoring_cycle(self) -> Dict[str, Any]:
        """Run a single monitoring cycle."""
        self.logger.info("Running monitoring cycle")
        
        try:
            result = await self.orchestrator.monitor_agent.execute()
            
            self.logger.info("Monitoring cycle completed",
                           metrics_collected=result.get("metrics_collected", 0),
                           anomalies_detected=result.get("anomalies_detected", 0))
            
            return result
            
        except Exception as e:
            self.logger.error("Monitoring cycle failed", error=str(e))
            return {"error": str(e)}
    
    async def get_dashboard_data(self) -> Dict[str, Any]:
        """Get comprehensive dashboard data."""
        return self.orchestrator.get_system_dashboard()
    
    async def approve_action(self, action_id: str, approved: bool) -> Dict[str, Any]:
        """Approve or reject a pending action."""
        return await self.orchestrator.executor_agent.approve_action(action_id, approved)
    
    def get_pending_approvals(self) -> list:
        """Get list of actions pending approval."""
        return self.orchestrator.executor_agent.get_pending_approvals()
    
    def enable_workflow(self, workflow_id: str) -> Dict[str, Any]:
        """Enable a workflow."""
        return self.orchestrator.enable_workflow(workflow_id)
    
    def disable_workflow(self, workflow_id: str) -> Dict[str, Any]:
        """Disable a workflow."""
        return self.orchestrator.disable_workflow(workflow_id)
    
    def set_simulation_mode(self, enabled: bool) -> None:
        """Enable or disable simulation mode."""
        self.simulation_mode = enabled

        async def _update_mode() -> None:
            await self.orchestrator.executor_agent.set_simulation_mode(enabled)

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(_update_mode())
        else:
            loop.create_task(_update_mode())

        self.logger.info("Simulation mode updated", enabled=enabled)


async def main() -> None:
    """Main entry point for the Cloud Cost Optimization Agent."""
    parser = argparse.ArgumentParser(description="Cloud Cost Optimization Agent")
    parser.add_argument("--mode", choices=["interactive", "single", "continuous", "monitor"], 
                       default="interactive", help="Execution mode")
    parser.add_argument("--simulation", action="store_true", default=True,
                       help="Run in simulation mode (no real changes)")
    parser.add_argument("--no-simulation", action="store_false", dest="simulation",
                       help="Run in live mode (make real changes)")
    parser.add_argument("--project-id", help="Google Cloud project ID")
    parser.add_argument("--location", default="us-central1", help="Google Cloud location")
    parser.add_argument("--memory-path", default="./memory", help="Path for agent memory storage")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"],
                       help="Logging level")
    
    args = parser.parse_args()
    
    # Setup logging
    setup_logging(args.log_level)
    logger = structlog.get_logger().bind(component="main")
    
    # Initialize agent
    agent = CloudCostOptimizationAgent(
        project_id=args.project_id,
        location=args.location,
        simulation_mode=args.simulation,
        memory_path=args.memory_path
    )
    
    try:
        if args.mode == "single":
            # Run single optimization cycle
            logger.info("Running single optimization cycle")
            result = await agent.run_single_optimization()
            print(json.dumps(result, indent=2, default=str))
            
        elif args.mode == "monitor":
            # Run single monitoring cycle
            logger.info("Running single monitoring cycle")
            result = await agent.run_monitoring_cycle()
            print(json.dumps(result, indent=2, default=str))
            
        elif args.mode == "continuous":
            # Run in continuous mode
            logger.info("Starting continuous mode")
            await agent.start()
            
            try:
                # Keep running until interrupted
                while True:
                    await asyncio.sleep(60)
                    dashboard = await agent.get_dashboard_data()
                    logger.info("System status", 
                              active_workflows=len([w for w in dashboard["workflows"]["workflows"] if w["status"] != "idle"]),
                              pending_approvals=len(dashboard["pending_approvals"]))
                    
            except KeyboardInterrupt:
                logger.info("Received interrupt signal, stopping...")
                await agent.stop()
                
        elif args.mode == "interactive":
            # Interactive mode
            await run_interactive_mode(agent, logger)
            
    except Exception as e:
        logger.error("Agent execution failed", error=str(e))
        raise


async def run_interactive_mode(agent: CloudCostOptimizationAgent, logger) -> None:
    """Run agent in interactive mode."""
    logger.info("Starting interactive mode")
    
    print("\n🤖 Cloud Cost Optimization Agent - Interactive Mode")
    print("=" * 60)
    print("Available commands:")
    print("  1. run       - Run single optimization cycle")
    print("  2. monitor   - Run monitoring cycle")
    print("  3. dashboard - Show system dashboard")
    print("  4. approvals - Show pending approvals")
    print("  5. approve   - Approve/reject an action")
    print("  6. workflows - Manage workflows")
    print("  7. sim-mode  - Toggle simulation mode")
    print("  8. start     - Start continuous mode")
    print("  9. stop      - Stop continuous mode")
    print("  h. help      - Show this help")
    print("  q. quit      - Exit")
    print()
    
    continuous_running = False
    
    while True:
        try:
            if continuous_running:
                print(f"[CONTINUOUS MODE] ", end="")
            
            command = input("agent> ").strip().lower()
            
            if command in ["q", "quit", "exit"]:
                if continuous_running:
                    await agent.stop()
                print("Goodbye! 👋")
                break
                
            elif command in ["1", "run"]:
                print("Running optimization cycle...")
                result = await agent.run_single_optimization()
                print(f"✅ Optimization complete!")
                print(f"   Potential savings: ${result.get('total_potential_savings', 0):.2f}/month")
                print(f"   Actions executed: {result.get('actions_executed', 0)}")
                print(f"   Pending approvals: {result.get('pending_approvals', 0)}")
                
            elif command in ["2", "monitor"]:
                print("Running monitoring cycle...")
                result = await agent.run_monitoring_cycle()
                print(f"✅ Monitoring complete!")
                print(f"   Metrics collected: {result.get('metrics_collected', 0)}")
                print(f"   Anomalies detected: {result.get('anomalies_detected', 0)}")
                
            elif command in ["3", "dashboard"]:
                print("Fetching dashboard data...")
                dashboard = await agent.get_dashboard_data()
                print("\n📊 System Dashboard")
                print("-" * 40)
                print(f"Simulation Mode: {agent.simulation_mode}")
                print(f"Active Workflows: {len([w for w in dashboard['workflows']['workflows'] if w['status'] != 'idle'])}")
                print(f"Pending Approvals: {len(dashboard['pending_approvals'])}")
                
                if dashboard.get('recent_savings'):
                    total_recent = sum(s.get('value', 0) for s in dashboard['recent_savings'])
                    print(f"Recent Savings: ${total_recent:.2f}")
                
            elif command in ["4", "approvals"]:
                approvals = agent.get_pending_approvals()
                if approvals:
                    print(f"\n📋 Pending Approvals ({len(approvals)})")
                    print("-" * 40)
                    for i, approval in enumerate(approvals, 1):
                        print(f"{i}. {approval['action_id']}")
                        print(f"   Resource: {approval['resource_id']}")
                        print(f"   Action: {approval['action_type']}")
                        print(f"   Savings: ${approval['estimated_savings']:.2f}/month")
                        print(f"   Risk: {approval['risk_level']}")
                else:
                    print("No pending approvals")
                    
            elif command in ["5", "approve"]:
                approvals = agent.get_pending_approvals()
                if not approvals:
                    print("No pending approvals")
                    continue
                    
                print("\nPending approvals:")
                for i, approval in enumerate(approvals, 1):
                    print(f"{i}. {approval['action_id']} - ${approval['estimated_savings']:.2f}/month")
                
                try:
                    choice = int(input("Enter approval number: ")) - 1
                    if 0 <= choice < len(approvals):
                        action_id = approvals[choice]['action_id']
                        approve = input(f"Approve action {action_id}? (y/n): ").lower().startswith('y')
                        result = await agent.approve_action(action_id, approve)
                        print(f"✅ Action {'approved' if approve else 'rejected'}: {result.get('status')}")
                    else:
                        print("Invalid choice")
                except ValueError:
                    print("Please enter a valid number")
                    
            elif command in ["6", "workflows"]:
                dashboard = await agent.get_dashboard_data()
                workflows = dashboard['workflows']['workflows']
                print(f"\n⚙️  Workflows ({len(workflows)})")
                print("-" * 40)
                for w in workflows:
                    status_emoji = "✅" if w['enabled'] else "⏸️"
                    print(f"{status_emoji} {w['name']} - {w['status']}")
                    print(f"   Schedule: {w['schedule']}")
                    
            elif command in ["7", "sim-mode"]:
                current = agent.simulation_mode
                new_mode = not current
                agent.set_simulation_mode(new_mode)
                print(f"Simulation mode: {current} → {new_mode}")
                
            elif command in ["8", "start"]:
                if not continuous_running:
                    print("Starting continuous mode...")
                    await agent.start()
                    continuous_running = True
                    print("✅ Continuous mode started")
                else:
                    print("Already running in continuous mode")
                    
            elif command in ["9", "stop"]:
                if continuous_running:
                    print("Stopping continuous mode...")
                    await agent.stop()
                    continuous_running = False
                    print("✅ Continuous mode stopped")
                else:
                    print("Not running in continuous mode")
                    
            elif command in ["h", "help"]:
                print("\nAvailable commands:")
                print("  1/run      - Run single optimization cycle")
                print("  2/monitor  - Run monitoring cycle") 
                print("  3/dashboard- Show system dashboard")
                print("  4/approvals- Show pending approvals")
                print("  5/approve  - Approve/reject an action")
                print("  6/workflows- Manage workflows")
                print("  7/sim-mode - Toggle simulation mode")
                print("  8/start    - Start continuous mode")
                print("  9/stop     - Stop continuous mode")
                print("  q/quit     - Exit")
                
            else:
                print(f"Unknown command: {command}. Type 'h' for help.")
                
        except KeyboardInterrupt:
            if continuous_running:
                await agent.stop()
            print("\nGoodbye! 👋")
            break
        except Exception as e:
            logger.error("Interactive command failed", command=command, error=str(e))
            print(f"❌ Error: {str(e)}")


if __name__ == "__main__":
    asyncio.run(main())