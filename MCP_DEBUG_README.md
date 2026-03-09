# StudyForge Autonomous Debug MCP Server

## Overview

The StudyForge Autonomous Debug MCP Server provides comprehensive debugging capabilities for the StudyForge application using the Model Context Protocol (MCP). This server can analyze, diagnose, and suggest fixes for issues in the StudyForge codebase autonomously.

## Features

### 🔍 **Code Analysis**
- **analyze_codebase**: Comprehensive analysis of the entire codebase for common issues, import errors, and structural problems
- **detect_import_errors**: Detect and analyze import errors in specific files or recursively
- **check_imports**: Validate import statements and module availability
- **check_structure**: Verify project structure follows expected patterns
- **check_dependencies**: Analyze dependency issues and version conflicts

### 🗄️ **Database Validation**
- **validate_database_schema**: Validate database schema and check for missing tables/columns
- **check_expected_tables**: Verify all required tables exist (settings, topics, questions, etc.)
- **check_critical_columns**: Ensure essential columns are present in key tables
- **schema_compatibility**: Validate schema against PRD requirements

### 🎨 **GUI Component Analysis**
- **analyze_gui_components**: Analyze GUI components for theme issues, widget problems, and layout errors
- **check_theme**: Validate theme application and light theme support
- **check_widgets**: Verify widget initialization and error handling
- **check_layout**: Analyze layout and positioning issues

### ⚡ **Performance Analysis**
- **analyze_performance**: Identify performance bottlenecks and optimization opportunities
- **check_database_queries**: Detect inefficient database queries (SELECT *, missing indexes)
- **check_memory_usage**: Identify potential memory leaks and high memory usage
- **check_startup_time**: Analyze application startup performance

### 🐛 **Error Pattern Detection**
- **detect_error_patterns**: Detect common error patterns and anti-patterns
- **check_exception_handling**: Validate proper exception handling practices
- **check_logging**: Ensure proper logging practices are followed
- **check_resource_management**: Verify proper resource cleanup

### 🔧 **Fix Suggestions**
- **suggest_fixes**: Analyze detected issues and suggest specific fixes
- **import_fixes**: Solutions for import errors and module availability
- **syntax_fixes**: Guidance for syntax errors and code structure
- **theme_fixes**: Solutions for theme application issues
- **database_fixes**: Guidance for database connection and schema issues

### 🧪 **Test Runner**
- **run_tests**: Execute automated tests and diagnostics
- **test_type**: Support for all, unit, integration, and diagnostics test types
- **verbose_mode**: Optional verbose output for detailed test results
- **import_tests**: Validate key module imports

### ⚙️ **Configuration Validation**
- **validate_configuration**: Validate configuration files and settings
- **check_settings**: Verify settings configuration files
- **check_requirements**: Validate requirements.txt and dependencies
- **check_paths**: Ensure file paths and directory structure are correct

### 📦 **Dependency Analysis**
- **analyze_dependencies**: Analyze Python dependencies and their compatibility
- **check_versions**: Validate dependency version compatibility
- **check_conflicts**: Detect dependency conflicts
- **check_missing**: Identify missing dependencies

## Installation

1. Install the MCP server package:
```bash
pip install mcp-server
```

2. Ensure you're in the StudyForge project directory:
```bash
cd d:\StudyPilot\studyforge
```

## Usage

### Starting the MCP Server

Run the startup script to begin the autonomous debugging server:

```bash
python start_mcp_debug_server.py
```

The server will start and display:
- Server startup confirmation
- Instructions for use
- Status messages

### Using the MCP Server

The MCP server provides 10 specialized tools for debugging StudyForge:

1. **Code Analysis Tools**
   - `analyze_codebase`: Full codebase analysis
   - `detect_import_errors`: Import error detection

2. **Database Tools**
   - `validate_database_schema`: Schema validation

3. **GUI Analysis Tools**
   - `analyze_gui_components`: GUI component analysis

4. **Performance Tools**
   - `analyze_performance`: Performance bottleneck detection

5. **Error Detection Tools**
   - `detect_error_patterns`: Common error pattern detection

6. **Fix Suggestion Tools**
   - `suggest_fixes`: Issue-specific fix suggestions

7. **Testing Tools**
   - `run_tests`: Automated test execution

8. **Configuration Tools**
   - `validate_configuration`: Configuration validation

9. **Dependency Tools**
   - `analyze_dependencies`: Dependency analysis

## Example Usage

### Analyze Entire Codebase
```json
{
  "tool": "analyze_codebase",
  "arguments": {
    "target_files": [],
    "check_imports": true,
    "check_structure": true,
    "check_dependencies": true
  }
}
```

### Check Database Schema
```json
{
  "tool": "validate_database_schema",
  "arguments": {
    "db_path": "data_store/studyforge.db"
  }
}
```

### Analyze GUI Components
```json
{
  "tool": "analyze_gui_components",
  "arguments": {
    "check_theme": true,
    "check_widgets": true,
    "check_layout": true
  }
}
```

### Run All Tests
```json
{
  "tool": "run_tests",
  "arguments": {
    "test_type": "all",
    "verbose": true
  }
}
```

## Output Format

All tools return structured JSON responses with:

- **timestamp**: When the analysis was performed
- **summary**: High-level summary of findings
- **issues**: Detailed list of detected issues with severity levels
- **recommendations**: Actionable suggestions for fixes
- **status**: Success or error status

### Issue Severity Levels
- **critical**: Issues that prevent the application from running
- **warning**: Issues that affect functionality or code quality
- **info**: Informational issues or suggestions

### Issue Types
- **missing_directory**: Required directories not found
- **missing_file**: Required files not found
- **syntax_error**: Python syntax errors
- **import_error**: Import statement issues
- **theme_issues**: Theme-related problems
- **database_issues**: Database schema or connection problems
- **performance_issues**: Performance bottlenecks
- **configuration_issues**: Configuration file problems

## Integration with StudyForge

The MCP server is designed to work seamlessly with the StudyForge application:

1. **Autonomous Operation**: Can run independently to diagnose issues
2. **Comprehensive Coverage**: Analyzes all major components of StudyForge
3. **Actionable Results**: Provides specific, implementable fix suggestions
4. **Real-time Analysis**: Can analyze issues as they occur
5. **Integration Ready**: Designed to work with StudyForge's architecture

## Troubleshooting

### Common Issues

1. **Import Errors**
   - Ensure all dependencies are installed
   - Check Python path configuration
   - Verify module structure

2. **Database Issues**
   - Verify database file exists and is accessible
   - Check schema matches expected structure
   - Validate table and column names

3. **GUI Issues**
   - Ensure theme files are properly configured
   - Check widget initialization
   - Verify error handling is implemented

4. **Performance Issues**
   - Look for inefficient database queries
   - Check for memory leaks
   - Analyze startup time bottlenecks

### Getting Help

If you encounter issues with the MCP server:

1. Check the server logs for detailed error messages
2. Verify all dependencies are installed correctly
3. Ensure you're running from the correct directory
4. Check the StudyForge project structure matches expectations

## Development

### Adding New Tools

To add new debugging tools to the MCP server:

1. Define the tool function in `_register_tools()`
2. Create the async tool handler method
3. Add appropriate input validation
4. Include comprehensive error handling
5. Update this documentation

### Tool Best Practices

- Use descriptive tool names
- Provide clear tool descriptions
- Implement proper input validation
- Include comprehensive error handling
- Return structured, actionable results
- Use appropriate severity levels for issues

## Security Considerations

- The MCP server has full access to the StudyForge codebase
- Ensure the server is run in a secure environment
- Be cautious when analyzing sensitive configuration files
- Log all tool usage for audit purposes

## Performance

- The MCP server is designed for comprehensive analysis
- Large codebases may take time to analyze completely
- Consider using targeted analysis for specific issues
- Use verbose mode for detailed debugging information

## Future Enhancements

Potential future improvements to the MCP server:

1. **Real-time Monitoring**: Continuous monitoring of the application
2. **Automated Fixes**: Automatic application of simple fixes
3. **Integration with IDE**: Direct integration with development environments
4. **Performance Profiling**: Detailed performance analysis and profiling
5. **Security Analysis**: Security vulnerability detection
6. **Code Quality Metrics**: Code quality and maintainability analysis

## Support

For support with the StudyForge MCP Debug Server:

1. Check this documentation first
2. Review the server logs for error details
3. Verify your StudyForge installation is complete
4. Ensure all dependencies are properly installed

The MCP server is a powerful tool for maintaining and debugging the StudyForge application. Use it regularly to ensure code quality and identify potential issues early.