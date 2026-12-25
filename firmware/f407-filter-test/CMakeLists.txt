cmake_minimum_required(VERSION 3.22)
project(f407_filter_test LANGUAGES C ASM)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# Reuse bundled ST HAL/CMSIS from sibling STM32 workspace by default.
set(STM32_DRIVERS "${CMAKE_CURRENT_SOURCE_DIR}/Drivers"
    CACHE PATH "Directory containing CMSIS and STM32F4xx_HAL_Driver")
if(NOT EXISTS "${STM32_DRIVERS}/CMSIS/Device/ST/STM32F4xx/Include/stm32f407xx.h")
    message(FATAL_ERROR "Set -DSTM32_DRIVERS=<path> to an STM32CubeF4 Drivers directory")
endif()

set(HAL_DIR "${STM32_DRIVERS}/STM32F4xx_HAL_Driver")
set(HAL_SOURCES)
foreach(module IN ITEMS hal hal_cortex hal_rcc hal_rcc_ex hal_flash hal_flash_ex
                        hal_gpio hal_dma hal_adc hal_adc_ex hal_pwr hal_pwr_ex hal_uart)
    list(APPEND HAL_SOURCES "${HAL_DIR}/Src/stm32f4xx_${module}.c")
endforeach()

add_library(st_hal STATIC ${HAL_SOURCES})
target_include_directories(st_hal PUBLIC
    Core/Inc "${HAL_DIR}/Inc" "${HAL_DIR}/Inc/Legacy"
    "${STM32_DRIVERS}/CMSIS/Include"
    "${STM32_DRIVERS}/CMSIS/Device/ST/STM32F4xx/Include")
target_compile_definitions(st_hal PUBLIC USE_HAL_DRIVER STM32F407xx HSE_VALUE=8000000U)

add_executable(f407_filter_test.elf
    Core/Src/main.c
    Core/Src/filter_test_dsp.c
    Core/Src/syscalls.c
    Core/Src/system_stm32f4xx.c
    startup_stm32f407xx.s)
target_link_libraries(f407_filter_test.elf PRIVATE st_hal m)
target_compile_options(f407_filter_test.elf PRIVATE -Wall -Wextra -Werror -Wdouble-promotion)
target_link_options(f407_filter_test.elf PRIVATE
    "-T${CMAKE_CURRENT_SOURCE_DIR}/stm32f407.ld"
    "-Wl,-Map=${CMAKE_CURRENT_BINARY_DIR}/f407_filter_test.map,--gc-sections,--print-memory-usage")
set_property(TARGET f407_filter_test.elf APPEND PROPERTY LINK_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/stm32f407.ld")

add_custom_command(TARGET f407_filter_test.elf POST_BUILD
    COMMAND ${CMAKE_OBJCOPY} -O binary $<TARGET_FILE:f407_filter_test.elf>
            "${CMAKE_CURRENT_BINARY_DIR}/f407_filter_test.bin"
    COMMAND ${CMAKE_OBJCOPY} -O ihex $<TARGET_FILE:f407_filter_test.elf>
            "${CMAKE_CURRENT_BINARY_DIR}/f407_filter_test.hex"
    COMMAND ${CMAKE_SIZE} $<TARGET_FILE:f407_filter_test.elf>)
